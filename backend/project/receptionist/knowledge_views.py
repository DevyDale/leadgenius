"""
Knowledge Centre endpoints (Milestone 2), mixed into BusinessViewSet so
they share its tenant-scoped get_object(), job queueing and URL space:
/api/receptionist/businesses/{id}/knowledge/...

Permissions (receptionist/roles.py):
* any member of the business's tenant can read, add and edit information
  (their changes are saved as "awaiting verification");
* OWNER/ADMIN can verify, mark outdated, resolve conflicts, delete
  verified information and change the trust policy.

Used identically by receptionist.html and the Flutter app; see
docs/API_KNOWLEDGE.md.
"""
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response

from . import roles, tasks
from .knowledge import entries as knowledge_entries
from .knowledge import governance
from .knowledge import indexing as knowledge_indexing
from .models import KnowledgeConflict, KnowledgeGap
from .serializers import (
    KnowledgeConflictSerializer, KnowledgeEntryInputSerializer, KnowledgeEntrySerializer,
    KnowledgeIngestionJobSerializer, KnowledgeSourceSerializer,
)

NOT_ALLOWED = "Only the business owner or an admin can do this."


def _forbidden(message=NOT_ALLOWED):
    return Response({'error': message}, status=status.HTTP_403_FORBIDDEN)


def _truthy(value, default=None):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).lower() in ('1', 'true', 'yes', 'on')


class KnowledgeCentreActions:

    # ── helpers ───────────────────────────────────────────────────────────

    def _curator(self, business):
        return roles.can_curate_knowledge(self.request.user, business)

    def _queue_entry(self, business, entry):
        return self._queue(business, 'ENTRY', tasks.index_knowledge_source, entry.source_id, source=entry.source)

    def _entry_response(self, business, entry, job=None, code=status.HTTP_200_OK):
        context = {'conflicting_ids': governance.conflicting_source_ids(business)}
        payload = {'entry': KnowledgeEntrySerializer(entry, context=context).data,
                   'job': KnowledgeIngestionJobSerializer(job).data if job else None}
        return Response(payload, status=code)

    def _save_entry(self, business, data, entry=None, gap=None):
        """Validate, save and queue indexing. Returns a Response."""
        curator = self._curator(business)
        try:
            entry, changed = governance.save_entry(
                business, self.request.user, data['kind'], data.get('title', ''), data.get('body', ''),
                data.get('data') or {}, entry=entry, verify=data.get('verify'), gap=gap, curator=curator)
        except knowledge_entries.EntryValidationError as exc:
            return Response({'error': 'Please check the highlighted fields.', 'fields': exc.errors},
                            status=status.HTTP_400_BAD_REQUEST)
        except governance.DuplicateKnowledge as exc:
            existing = exc.existing
            return Response({'error': f'This information is already in your knowledge base ("{existing.title or existing.url}").',
                             'source': KnowledgeSourceSerializer(existing).data}, status=status.HTTP_409_CONFLICT)
        job = None
        if changed:
            job = self._queue_entry(business, entry)
            if job is None:
                return Response({'error': 'Saved, but it could not be made available to your receptionist yet. '
                                          'Use "Re-index" to try again.',
                                 'entry': KnowledgeEntrySerializer(entry).data},
                                status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return self._entry_response(business, entry, job,
                                    code=status.HTTP_202_ACCEPTED if changed else status.HTTP_200_OK)

    # ── overview ──────────────────────────────────────────────────────────

    @action(detail=True, methods=['get'], url_path='knowledge/centre')
    def knowledge_centre(self, request, pk=None):
        """Everything the Knowledge Centre header needs, phrased as work to do."""
        business = self.get_object()
        trust = governance.trust_summary(business)
        entries_by_kind = dict(business.knowledge_entries.values_list('kind').annotate(n=Count('id')))
        open_gaps = business.knowledge_gaps.filter(resolved_at__isnull=True)
        return Response({
            'trust': trust,
            'entries_by_kind': entries_by_kind,
            'entry_count': sum(entries_by_kind.values()),
            'source_count': sum(trust.values()),
            'open_conflicts': business.knowledge_conflicts.filter(status='OPEN').count(),
            'unanswered_questions': open_gaps.count(),
            'unanswered_question_asks': sum(open_gaps.values_list('occurrence_count', flat=True)),
            'needs_attention': trust['CONFLICTING'] + trust['OUTDATED'] + trust['AWAITING_VERIFICATION'],
            'policy': {'review_days': business.knowledge_review_days,
                       'prefer_verified': business.prefer_verified_knowledge},
            'can_curate': self._curator(business),
        })

    # ── entries ───────────────────────────────────────────────────────────

    @action(detail=True, methods=['get', 'post'], url_path='knowledge/entries')
    def knowledge_entries(self, request, pk=None):
        business = self.get_object()
        if request.method == 'POST':
            serializer = KnowledgeEntryInputSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            return self._save_entry(business, serializer.validated_data)
        entries = business.knowledge_entries.select_related('source', 'source__verified_by', 'source__business',
                                                            'updated_by')
        kind = (request.query_params.get('kind') or '').upper()
        if kind:
            entries = entries.filter(kind=kind)
        query = (request.query_params.get('q') or '').strip()
        if query:
            entries = entries.filter(Q(title__icontains=query) | Q(body__icontains=query))
        conflicting = governance.conflicting_source_ids(business)
        data = KnowledgeEntrySerializer(entries, many=True, context={'conflicting_ids': conflicting}).data
        wanted_trust = (request.query_params.get('trust') or '').upper()
        if wanted_trust:
            data = [item for item in data if item['trust'] == wanted_trust]
        return Response(data)

    @action(detail=True, methods=['get', 'patch', 'delete'], url_path=r'knowledge/entries/(?P<entry_id>[0-9]+)')
    def knowledge_entry_detail(self, request, pk=None, entry_id=None):
        business = self.get_object()
        entry = get_object_or_404(business.knowledge_entries.select_related('source'), pk=entry_id)
        if request.method == 'GET':
            return self._entry_response(business, entry)
        if request.method == 'DELETE':
            # Members may remove their own unverified additions; anything
            # else (verified, or someone else's) is the owner's/admin's call.
            own_unverified = entry.created_by_id == request.user.pk and not entry.source.verified_at
            if not (self._curator(business) or own_unverified):
                return _forbidden("Only the business owner or an admin can remove this information.")
            if self._active_jobs(business).filter(source=entry.source).exclude(status='PENDING').exists():
                return Response({'error': 'This information is still being processed.'}, status=status.HTTP_409_CONFLICT)
            entry.source.delete()  # cascades to the entry, its chunks and any conflict involving it
            knowledge_indexing.refresh_business_status(business.pk)
            governance.safe_scan(business)
            return Response(status=status.HTTP_204_NO_CONTENT)
        merged = {'kind': entry.kind, 'title': entry.title, 'body': entry.body, 'data': entry.data}
        merged.update({k: v for k, v in request.data.items() if k in ('kind', 'title', 'body', 'data', 'verify')})
        serializer = KnowledgeEntryInputSerializer(data=merged)
        serializer.is_valid(raise_exception=True)
        return self._save_entry(business, serializer.validated_data, entry=entry)

    # ── trust actions on any source (pages, documents, entries) ───────────

    @action(detail=True, methods=['post'], url_path=r'knowledge/sources/(?P<source_id>[0-9]+)/verify')
    def knowledge_source_verify(self, request, pk=None, source_id=None):
        business = self.get_object()
        source = get_object_or_404(business.knowledge_sources, pk=source_id)
        if not self._curator(business):
            return _forbidden()
        verified = _truthy(request.data.get('verified'), default=True)
        if verified and source.status != 'INDEXED':
            return Response({'error': 'This information is not ready yet. Try again once it has been processed.'},
                            status=status.HTTP_409_CONFLICT)
        governance.set_verified(source, request.user, verified)
        governance.safe_scan(business)
        source.refresh_from_db()
        return Response(KnowledgeSourceSerializer(
            source, context={'conflicting_ids': governance.conflicting_source_ids(business)}).data)

    @action(detail=True, methods=['post'], url_path=r'knowledge/sources/(?P<source_id>[0-9]+)/outdated')
    def knowledge_source_outdated(self, request, pk=None, source_id=None):
        business = self.get_object()
        source = get_object_or_404(business.knowledge_sources, pk=source_id)
        if not self._curator(business):
            return _forbidden()
        governance.set_outdated(source, _truthy(request.data.get('outdated'), default=True))
        governance.safe_scan(business)
        source.refresh_from_db()
        return Response(KnowledgeSourceSerializer(
            source, context={'conflicting_ids': governance.conflicting_source_ids(business)}).data)

    # ── conflicts ─────────────────────────────────────────────────────────

    @action(detail=True, methods=['get'], url_path='knowledge/conflicts')
    def knowledge_conflicts(self, request, pk=None):
        business = self.get_object()
        conflicts = business.knowledge_conflicts.select_related('source_a', 'source_b', 'resolved_by')
        wanted = (request.query_params.get('status') or 'OPEN').upper()
        if wanted != 'ALL':
            conflicts = conflicts.filter(status=wanted)
        return Response(KnowledgeConflictSerializer(conflicts[:200], many=True).data)

    @action(detail=True, methods=['post'], url_path='knowledge/conflicts/scan')
    def knowledge_conflicts_scan(self, request, pk=None):
        business = self.get_object()
        result = governance.safe_scan(business)
        if result is None:
            return Response({'error': 'Could not check for conflicts right now.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(result)

    @action(detail=True, methods=['post'], url_path=r'knowledge/conflicts/(?P<conflict_id>[0-9]+)/resolve')
    def knowledge_conflict_resolve(self, request, pk=None, conflict_id=None):
        business = self.get_object()
        conflict = get_object_or_404(KnowledgeConflict.objects.select_related('source_a', 'source_b', 'business'),
                                     pk=conflict_id, business=business)
        if not self._curator(business):
            return _forbidden()
        resolution = str(request.data.get('resolution', '')).upper()
        try:
            conflict, entry = governance.resolve_conflict(conflict, request.user, resolution,
                                                          answer=str(request.data.get('answer', ''))[:20000])
        except knowledge_entries.EntryValidationError as exc:
            return Response({'error': 'Please check the highlighted fields.', 'fields': exc.errors},
                            status=status.HTTP_400_BAD_REQUEST)
        except governance.DuplicateKnowledge:
            return Response({'error': 'That exact information is already in your knowledge base. '
                                      'Choose it instead of entering it again.'}, status=status.HTTP_409_CONFLICT)
        except ValueError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        job = self._queue_entry(business, entry) if entry is not None else None
        return Response({'conflict': KnowledgeConflictSerializer(conflict).data,
                         'job': KnowledgeIngestionJobSerializer(job).data if job else None})

    # ── knowledge gaps: answer directly ──────────────────────────────────

    @action(detail=True, methods=['post'], url_path=r'knowledge-gaps/(?P<gap_id>[0-9]+)/answer')
    def answer_knowledge_gap(self, request, pk=None, gap_id=None):
        """Turn the owner's answer to an unanswered customer question into
        indexed knowledge, then mark the question answered."""
        business = self.get_object()
        gap = get_object_or_404(KnowledgeGap, pk=gap_id, business=business)
        answer = str(request.data.get('answer', '')).strip()
        if not answer:
            return Response({'error': 'Write the answer your receptionist should give.'},
                            status=status.HTTP_400_BAD_REQUEST)
        if len(answer) > 20000:
            return Response({'error': 'Keep the answer under 20,000 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        curator = self._curator(business)
        try:
            entry, changed = governance.answer_gap(gap, request.user, answer,
                                                   verify=_truthy(request.data.get('verify')), curator=curator)
        except knowledge_entries.EntryValidationError as exc:
            return Response({'error': 'Please check the answer.', 'fields': exc.errors},
                            status=status.HTTP_400_BAD_REQUEST)
        except governance.DuplicateKnowledge as exc:
            return Response({'error': 'This answer is already in your knowledge base.',
                             'source': KnowledgeSourceSerializer(exc.existing).data}, status=status.HTTP_409_CONFLICT)
        job = self._queue_entry(business, entry) if changed else None
        from .serializers import KnowledgeGapSerializer
        gap.refresh_from_db()
        return Response({
            'gap': KnowledgeGapSerializer(gap).data,
            'entry': KnowledgeEntrySerializer(entry, context={
                'conflicting_ids': governance.conflicting_source_ids(business)}).data,
            'job': KnowledgeIngestionJobSerializer(job).data if job else None,
        }, status=status.HTTP_202_ACCEPTED if changed else status.HTTP_200_OK)
