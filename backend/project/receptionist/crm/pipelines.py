"""Pipeline and stage configuration, and the defaults every business gets.

Rules:
* every pipeline has at least one active stage of each category (OPEN, WON, LOST);
* a stage or lost reason that deals use is deactivated, never deleted, so
  history keeps its meaning; a stage with open deals cannot be switched off;
* exactly one default pipeline per business (database constraint);
* the default pipeline cannot be archived.
"""
import re

from django.db import transaction

from ..models import Business, Deal, LostReason, Pipeline, PipelineStage
from . import CrmError, templates

MAX_STAGES = 20
MAX_REASONS = 30
COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')


def ensure_defaults(business):
    """Create the business's default pipeline and lost reasons on first use.
    Idempotent and safe under concurrency (locks the business row)."""
    if business.pipelines.exists() and business.lost_reasons.exists():
        return
    with transaction.atomic():
        Business.objects.select_for_update().filter(pk=business.pk).first()
        if not business.pipelines.exists():
            _from_template(business, templates.template_for_industry(business.industry), None, default=True)
        if not business.lost_reasons.exists():
            LostReason.objects.bulk_create([
                LostReason(business=business, label=label, position=i, requires_note=note)
                for i, (label, note) in enumerate(templates.DEFAULT_LOST_REASONS)])


def default_pipeline(business):
    ensure_defaults(business)
    return business.pipelines.filter(is_default=True).first() or business.pipelines.filter(status='ACTIVE').first()


def _from_template(business, template_id, user, default=False, name=None, description=None):
    if template_id not in templates.TEMPLATES:
        raise CrmError('Choose one of the pipeline templates.', 'invalid', fields={'template': 'Unknown template.'})
    t_name, t_desc, stages = templates.TEMPLATES[template_id]
    pipeline = Pipeline.objects.create(business=business, name=(name or t_name)[:80],
                                       description=(t_desc if description is None else description)[:300],
                                       industry=template_id, is_default=default, created_by=user)
    PipelineStage.objects.bulk_create([
        PipelineStage(pipeline=pipeline, name=n, category=c, probability=p, color=col, position=i)
        for i, (n, c, p, col) in enumerate(stages)])
    return pipeline


@transaction.atomic
def create_pipeline(business, user, name, description='', template='general', stages=None):
    name = (name or '').strip()
    if not name:
        raise CrmError('Give the pipeline a name.', fields={'name': 'Required.'})
    if business.pipelines.filter(name__iexact=name, status='ACTIVE').exists():
        raise CrmError('There is already a pipeline with that name.', fields={'name': 'Already used.'})
    pipeline = _from_template(business, template or 'general', user, name=name, description=description or '')
    if stages is not None:
        set_stages(pipeline, stages)
    return pipeline


@transaction.atomic
def update_pipeline(pipeline, data):
    pipeline = Pipeline.objects.select_for_update().get(pk=pipeline.pk)
    unknown = set(data) - {'name', 'description', 'is_default', 'status'}
    if unknown:
        raise CrmError(f'Unknown fields: {", ".join(sorted(unknown))}.')
    if 'name' in data:
        name = str(data['name'] or '').strip()[:80]
        if not name:
            raise CrmError('Give the pipeline a name.', fields={'name': 'Required.'})
        pipeline.name = name
    if 'description' in data:
        pipeline.description = str(data['description'] or '')[:300]
    if 'status' in data:
        if data['status'] not in ('ACTIVE', 'ARCHIVED'):
            raise CrmError('Status must be ACTIVE or ARCHIVED.', fields={'status': 'Invalid.'})
        if data['status'] == 'ARCHIVED' and (pipeline.is_default or data.get('is_default')):
            raise CrmError('Make another pipeline the default before archiving this one.', 'is_default')
        pipeline.status = data['status']
    if data.get('is_default') is True and not pipeline.is_default:
        if pipeline.status != 'ACTIVE':
            raise CrmError('Only an active pipeline can be the default.', 'invalid')
        Pipeline.objects.filter(business_id=pipeline.business_id, is_default=True).update(is_default=False)
        pipeline.is_default = True
    elif data.get('is_default') is False and pipeline.is_default:
        raise CrmError('Choose another pipeline as the default instead.', 'is_default')
    pipeline.save()
    return pipeline


def _clean_probability(value, label):
    if value in (None, ''):
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise CrmError(f'{label}: probability must be a whole number from 0 to 100.', fields={'probability': 'Invalid.'})
    if not 0 <= value <= 100:
        raise CrmError(f'{label}: probability must be from 0 to 100.', fields={'probability': 'Out of range.'})
    return value


@transaction.atomic
def set_stages(pipeline, stages):
    """Replace the pipeline's stage list (in order). Each item: {id?, name,
    category, probability?, color?, description?, is_active?}."""
    pipeline = Pipeline.objects.select_for_update().get(pk=pipeline.pk)
    if not isinstance(stages, list) or not stages:
        raise CrmError('Give the list of stages.', fields={'stages': 'Required.'})
    if len(stages) > MAX_STAGES:
        raise CrmError(f'A pipeline can have up to {MAX_STAGES} stages.', fields={'stages': 'Too many.'})
    existing = {s.pk: s for s in pipeline.stages.all()}
    names, kept, rows = set(), set(), []
    for i, item in enumerate(stages):
        if not isinstance(item, dict):
            raise CrmError('Each stage must be an object.', fields={'stages': 'Invalid.'})
        name = str(item.get('name') or '').strip()[:60]
        if not name:
            raise CrmError(f'Stage {i + 1} needs a name.', fields={'stages': 'A stage has no name.'})
        if name.lower() in names:
            raise CrmError(f'Two stages are called "{name}".', fields={'stages': 'Duplicate name.'})
        names.add(name.lower())
        category = item.get('category', 'OPEN')
        if category not in ('OPEN', 'WON', 'LOST'):
            raise CrmError(f'{name}: category must be OPEN, WON or LOST.', fields={'stages': 'Invalid category.'})
        color = str(item.get('color') or '')
        if color and not COLOR_RE.match(color):
            raise CrmError(f'{name}: colour must look like #10B981.', fields={'stages': 'Invalid colour.'})
        stage_id = item.get('id')
        stage = existing.get(stage_id) if stage_id is not None else None
        if stage_id is not None and stage is None:
            raise CrmError('A stage does not belong to this pipeline.', 'not_found', 404)
        active = item.get('is_active', True) is not False
        if stage is not None:
            if stage.category != category and stage.deals.exists():
                raise CrmError(f'{name}: deals use this stage, so its category cannot change. Add a new stage instead.',
                               'stage_in_use', 409)
            if not active and stage.is_active and stage.deals.filter(status='OPEN').exists():
                raise CrmError(f'Move the open deals out of "{stage.name}" before switching it off.', 'stage_in_use', 409)
            kept.add(stage.pk)
        rows.append((stage, dict(name=name, category=category, color=color, is_active=active, position=i,
                                 probability=_clean_probability(item.get('probability'), name),
                                 description=str(item.get('description') or '')[:200])))
    for category in ('OPEN', 'WON', 'LOST'):
        if not any(r[1]['category'] == category and r[1]['is_active'] for r in rows):
            word = {'OPEN': 'in-progress', 'WON': 'won', 'LOST': 'lost'}[category]
            raise CrmError(f'A pipeline needs at least one active {word} stage.', fields={'stages': f'No {word} stage.'})
    for stage_id, stage in existing.items():
        if stage_id in kept:
            continue
        if stage.deals.filter(status='OPEN').exists():
            raise CrmError(f'Move the open deals out of "{stage.name}" before removing it.', 'stage_in_use', 409)
        if Deal.objects.filter(stage=stage).exists() or Deal.objects.filter(closed_from_stage=stage).exists():
            stage.is_active = False            # history refers to it: keep, switched off
            stage.position = len(rows) + stage.position
            stage.save(update_fields=['is_active', 'position'])
        else:
            stage.delete()
    for stage, values in rows:
        if stage is None:
            PipelineStage.objects.create(pipeline=pipeline, **values)
        else:
            for k, v in values.items():
                setattr(stage, k, v)
            stage.save()
    pipeline.save(update_fields=['updated_at'])
    return pipeline


@transaction.atomic
def set_lost_reasons(business, reasons):
    if not isinstance(reasons, list) or not reasons:
        raise CrmError('Give the list of reasons.', fields={'reasons': 'Required.'})
    if len(reasons) > MAX_REASONS:
        raise CrmError(f'Up to {MAX_REASONS} reasons.', fields={'reasons': 'Too many.'})
    existing = {r.pk: r for r in LostReason.objects.select_for_update().filter(business=business)}
    kept, labels, rows = set(), set(), []
    for i, item in enumerate(reasons):
        label = str((item or {}).get('label') or '').strip()[:80]
        if not label:
            raise CrmError(f'Reason {i + 1} needs a label.', fields={'reasons': 'A reason has no label.'})
        if label.lower() in labels:
            raise CrmError(f'"{label}" is listed twice.', fields={'reasons': 'Duplicate.'})
        labels.add(label.lower())
        reason = existing.get(item.get('id')) if item.get('id') is not None else None
        if item.get('id') is not None and reason is None:
            raise CrmError('A reason does not belong to this business.', 'not_found', 404)
        if reason:
            kept.add(reason.pk)
        rows.append((reason, dict(label=label, position=i, is_active=item.get('is_active', True) is not False,
                                  requires_note=bool(item.get('requires_note', False)))))
    if not any(r[1]['is_active'] for r in rows):
        raise CrmError('Keep at least one active reason.', fields={'reasons': 'None active.'})
    for reason_id, reason in existing.items():
        if reason_id in kept:
            continue
        if reason.deals.exists():
            reason.is_active = False
            reason.save(update_fields=['is_active'])
        else:
            reason.delete()
    for reason, values in rows:
        if reason is None:
            LostReason.objects.create(business=business, **values)
        else:
            for k, v in values.items():
                setattr(reason, k, v)
            reason.save()


def stage_dict(s, counts=None):
    return {'id': s.id, 'name': s.name, 'description': s.description, 'position': s.position, 'color': s.color,
            'category': s.category, 'probability': s.probability, 'is_active': s.is_active,
            'is_won': s.is_won, 'is_lost': s.is_lost, **({'open_deals': counts.get(s.id, 0)} if counts is not None else {})}


def pipeline_dict(p, with_stages=True, counts=None):
    data = {'id': p.id, 'name': p.name, 'description': p.description, 'industry': p.industry, 'status': p.status,
            'is_default': p.is_default, 'created_at': p.created_at.isoformat(), 'updated_at': p.updated_at.isoformat()}
    if with_stages:
        data['stages'] = [stage_dict(s, counts) for s in p.stages.all()]
    return data
