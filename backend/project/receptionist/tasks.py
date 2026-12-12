import logging
from celery import shared_task
from django.db import transaction
from django.utils import timezone
from . import push
from .models import URGENCY_RANK, Business, CapturedLead, ChatConversation, PushSubscription

logger = logging.getLogger(__name__)


def enqueue(task, *args):
    """
    Returns True if the task was actually handed to the broker, False if
    not (e.g. Redis unreachable). Most callers fire-and-forget this from
    inside transaction.on_commit() with no way to act on the result (a
    visitor's chat reply must not fail just because background lead
    capture/push notification couldn't be queued) - but a caller that CAN
    still talk to its client (see BusinessViewSet.crawl) should check this
    rather than silently claiming success for work that was never queued.
    """
    try:
        task.delay(*args)
        return True
    except Exception:
        logger.exception('Could not queue %s; conversation and lead remain saved', task.name)
        return False


def _get_job(business_id, job_id, kind, source=None):
    """The job the view queued (by id, or - for run_crawl, whose queue
    signature stays (business_id,) for compatibility - the newest PENDING
    job of this kind), or a fresh one for callers that did not create one
    (shell, older queued messages)."""
    from .models import KnowledgeIngestionJob

    jobs = KnowledgeIngestionJob.objects.filter(business_id=business_id, kind=kind)
    job = None
    if job_id:
        job = KnowledgeIngestionJob.objects.filter(business_id=business_id, pk=job_id).first()
    if job is None:
        pending = jobs.filter(status='PENDING')
        if source is not None:
            pending = pending.filter(source=source)
        job = pending.order_by('-created_at').first()
    return job or KnowledgeIngestionJob.objects.create(business_id=business_id, kind=kind, source=source)


@shared_task(bind=True, max_retries=0)
def run_crawl(self, business_id, job_id=None):
    """
    Runs the website crawl + embed pipeline off the request/response cycle
    (see BusinessViewSet.crawl, which queues this and returns immediately).
    crawl_started_at is already set by the view before this is queued, so
    the only thing this task owns is crawl_finished_at/crawl_error - always
    written via a plain queryset .update(), independent of whatever
    services.crawl_and_embed_business's own @transaction.atomic block did
    or didn't commit, so a failure there can never leave a business stuck
    looking like a crawl is still running.
    """
    from . import services
    from .knowledge import indexing

    try:
        business = Business.objects.get(pk=business_id)
    except Business.DoesNotExist:
        return

    job = _get_job(business_id, job_id, 'CRAWL')
    indexing.start_job(job)
    try:
        stats = services.crawl_and_embed_business(business, job=job)
    except services.CrawlError as exc:
        Business.objects.filter(pk=business_id).update(crawl_finished_at=timezone.now(), crawl_error=str(exc))
        indexing.finish_job(job, 'FAILED', error=str(exc))
        return
    except Exception:
        logger.exception('Unexpected failure crawling business %s', business_id)
        message = 'Something went wrong while learning your website. Please try again.'
        Business.objects.filter(pk=business_id).update(crawl_finished_at=timezone.now(), crawl_error=message)
        indexing.finish_job(job, 'FAILED', error=message)
        return

    Business.objects.filter(pk=business_id).update(crawl_finished_at=timezone.now(), crawl_error='')
    failures = stats.pop('failures', [])
    indexing.finish_job(job, 'PARTIAL' if failures else 'SUCCEEDED', stats=stats, failures=failures)
    _scan_conflicts(business_id)


def _scan_conflicts(business_id):
    """After knowledge changes, refresh the Knowledge Centre's list of
    sources that disagree (never fails the job that called it)."""
    from .knowledge import governance

    business = Business.objects.filter(pk=business_id).first()
    if business is not None:
        governance.safe_scan(business)


@shared_task(bind=True, max_retries=0)
def index_knowledge_source(self, source_id, job_id=None):
    """Chunk + embed one uploaded document / pasted text source."""
    from .knowledge import indexing
    from .models import KnowledgeSource

    source = KnowledgeSource.objects.select_related('business').filter(pk=source_id).first()
    if source is None:
        return
    job = _get_job(source.business_id, job_id, 'ENTRY' if source.kind == 'ENTRY' else 'DOCUMENT', source=source)
    indexing.start_job(job)
    KnowledgeSource.objects.filter(pk=source_id).update(status='PROCESSING', error='')
    try:
        stats = indexing.index_source(source)
    except Exception as exc:
        friendly = isinstance(exc, indexing.ExtractionError)
        if not friendly:
            logger.exception('Unexpected failure indexing knowledge source %s', source_id)
        message = str(exc) if friendly else 'Could not process this document. Please try again.'
        indexing.mark_source_failed(source, message)
        indexing.finish_job(job, 'FAILED', error=message)
        return
    indexing.finish_job(job, 'SUCCEEDED', stats=stats)
    _scan_conflicts(source.business_id)


@shared_task(bind=True, max_retries=0)
def reindex_knowledge(self, business_id, job_id=None, force=False):
    """Re-chunk and re-embed every stored source without re-crawling."""
    from .knowledge import indexing

    business = Business.objects.filter(pk=business_id).first()
    if business is None:
        return
    job = _get_job(business_id, job_id, 'REINDEX')
    indexing.start_job(job)
    try:
        stats = indexing.reindex_business(business, force=force)
    except Exception:
        logger.exception('Unexpected failure re-indexing business %s', business_id)
        indexing.finish_job(job, 'FAILED', error='Re-indexing failed. Your existing knowledge is unchanged.')
        return
    failures = stats.pop('failures', [])
    if failures and not stats['sources_indexed']:
        status = 'FAILED'
    else:
        status = 'PARTIAL' if failures else 'SUCCEEDED'
    indexing.finish_job(job, status, stats=stats, failures=failures,
                        error='No source could be re-indexed.' if status == 'FAILED' else '')
    if status != 'FAILED':
        _scan_conflicts(business_id)


@shared_task(bind=True, max_retries=3)
def send_priority_push_notification(self, business_id, conversation_id, urgency, message_preview, subscription_ids=None):
    """
    Phase 5: "A new high-urgency conversation triggers push notification to
    a subscribed browser and a subscribed phone within seconds." Dispatched
    async from receptionist.chatbot.route_and_respond so it never blocks
    the visitor's chat response.
    """
    subscriptions = PushSubscription.objects.filter(business_id=business_id).select_related('user')
    if subscription_ids is not None:
        subscriptions = subscriptions.filter(pk__in=subscription_ids)
    # Milestone 6.1: only people who could open this conversation in the
    # dashboard (active role, location/department scope) get its content.
    from .platform import access
    conversation = ChatConversation.objects.select_related('business__tenant').filter(
        pk=conversation_id, business_id=business_id).first()
    if conversation is None:
        return {"subscriptions_notified": 0, "delivered": 0, "skipped": "conversation not found"}
    subscriptions = access.filter_subscriptions(subscriptions, conversation.business, conversation)
    # Same idea as ntfy's tag-to-emoji + priority model: a glanceable symbol
    # ahead of the title, plus the raw urgency passed through so the
    # service worker can scale vibration/persistence to match (see
    # leadgenius-push-sw.js) rather than every priority looking identical.
    URGENCY_EMOJI = {'CRITICAL': '🚨', 'HIGH': '⚠️', 'MEDIUM': '💬', 'LOW': 'ℹ️'}
    emoji = URGENCY_EMOJI.get(urgency, '')
    # chatbot.route_and_respond's capture() already creates/updates the
    # CapturedLead (with at least deterministic fields - action_intent,
    # recommended_action - set) synchronously, before this task is even
    # enqueued, so it's already available here - only ever using what was
    # actually volunteered or legitimately derived, never inventing detail
    # the notification shouldn't claim to know.
    lead = CapturedLead.objects.filter(conversation_id=conversation_id).first()
    title = f"{emoji} New lead: {lead.interest}".strip() if lead and lead.interest else f"{emoji} {urgency.title()} priority lead".strip()
    body_bits = [lead.name] if lead and lead.name else []
    body_bits.append(message_preview[:160])
    contact = (lead.phone or lead.email) if lead else ''
    if contact:
        body_bits.append(f"Contact: {contact}")
    if lead and lead.recommended_action:
        body_bits.append(lead.recommended_action)
    payload = {
        "title": title,
        "body": " — ".join(body_bits)[:300],
        "urgency": urgency,
        "url": f"/receptionist.html?business={business_id}&conversation={conversation_id}",
    }
    delivered, failed = 0, []
    for sub in subscriptions:
        try:
            delivered += bool(push.dispatch_push(sub, payload, urgency=urgency))
        except push.TransientPushError:
            failed.append(sub.id)
    if failed:
        raise self.retry(args=(business_id, conversation_id, urgency, message_preview),
                         kwargs={'subscription_ids': failed}, countdown=15 * (2 ** self.request.retries))
    return {"subscriptions_notified": len(subscriptions), "delivered": delivered}


@shared_task
def capture_lead_from_conversation(conversation_id, urgency):
    """
    Spec section 6: every escalated conversation becomes a Lead record,
    with structured data (name/contact/issue/interest/location/preferred
    contact) pulled from the transcript in one AI call. Runs async so
    extraction latency never blocks the visitor's chat reply.
    """
    from . import chatbot  # deferred: chatbot imports tasks, avoid a circular import at module load

    try:
        conversation = ChatConversation.objects.get(id=conversation_id)
    except ChatConversation.DoesNotExist:
        return {"captured": False, "reason": "conversation not found"}

    visitor_message_count = conversation.messages.filter(role='VISITOR').count()

    with transaction.atomic():
        lead, _ = CapturedLead.objects.select_for_update().get_or_create(
            conversation=conversation, defaults={'business': conversation.business, 'urgency': urgency},
        )
        # A long escalated thread re-enqueues this task on every subsequent
        # HIGH+ message; skip the AI extraction call entirely (not just its
        # writes) when nothing new has been said since the last time it ran
        # for this lead, instead of repeatedly paying for it with no new
        # information to show for it.
        if visitor_message_count > lead.extraction_message_count:
            info = chatbot.extract_lead_info(conversation)
            # Repeated extraction never overwrites staff changes or clears already-known fields.
            for field in chatbot.LEAD_EXTRACTION_FIELDS:
                if not getattr(lead, field) and isinstance(info.get(field), str) and info.get(field):
                    limit = lead._meta.get_field(field).max_length
                    setattr(lead, field, info[field][:limit] if limit else info[field])
            lead.extraction_message_count = visitor_message_count
        if URGENCY_RANK.get(urgency, 0) > URGENCY_RANK.get(lead.urgency, 0):
            lead.urgency = urgency
        # Contact info may have just become known above - keep it in sync.
        lead.recommended_action = chatbot.recommend_next_action(lead.urgency, bool(lead.phone), bool(lead.email))
        lead.save()
    return {'captured': True, 'lead_id': lead.id}


@shared_task(ignore_result=True)
def record_ai_usage(records):
    """Persist one AI request's usage records (ai_usage.flush queues this so
    the customer's reply never waits on the write)."""
    from . import ai_usage
    return ai_usage.save_records(records)


def _push_to(subscriptions, payload, urgency=None):
    delivered, failed = 0, []
    for sub in subscriptions:
        try:
            delivered += bool(push.dispatch_push(sub, payload, urgency=urgency))
        except push.TransientPushError:
            failed.append(sub.pk)
    return delivered, failed


@shared_task(bind=True, max_retries=3)
def send_team_notification(self, business_id, user_id, message, conversation_id=None, subscription_ids=None):
    """notify_team_member tool (Milestone 4): one team member's devices for
    this business. Retries only the devices whose push service was busy."""
    from .platform import access
    business = Business.objects.select_related('tenant').filter(pk=business_id).first()
    conversation = ChatConversation.objects.filter(pk=conversation_id, business_id=business_id).first() \
        if conversation_id else None
    if business is None or (conversation_id and conversation is None) or \
            not access.allowed_recipients(business, [user_id], conversation):
        # Milestone 6.1: never deliver to someone who has left the team or who
        # may not see the conversation it is about (re-checked at send time).
        return {'delivered': 0, 'skipped': 'recipient may not see this'}
    subscriptions = PushSubscription.objects.filter(business_id=business_id, user_id=user_id)
    if subscription_ids is not None:
        subscriptions = subscriptions.filter(pk__in=subscription_ids)
    url = f"/receptionist.html?business={business_id}" + (f"&conversation={conversation_id}" if conversation_id else '')
    delivered, failed = _push_to(list(subscriptions), {'title': 'Message from your AI receptionist', 'body': message[:300],
                                                       'urgency': 'HIGH', 'url': url}, urgency='HIGH')
    if failed:
        raise self.retry(args=(business_id, user_id, message, conversation_id), kwargs={'subscription_ids': failed},
                         countdown=15 * (2 ** self.request.retries))
    return {'delivered': delivered}


@shared_task(bind=True, max_retries=3)
def notify_tool_approval(self, execution_id, subscription_ids=None):
    """Tell the business's owners/admins that an AI action is waiting for them."""
    from accounts.models import TenantMembership
    from .models import ToolExecution
    from .tools import registry

    execution = ToolExecution.objects.select_related('business__tenant').filter(pk=execution_id).first()
    if execution is None or execution.status != 'AWAITING_APPROVAL':
        return {'skipped': True}
    tenant = execution.business.tenant
    approvers = set(TenantMembership.objects.filter(tenant=tenant, is_active=True, role__in=('OWNER', 'ADMIN'))
                    .values_list('user_id', flat=True)) | {tenant.owner_id}
    from .platform import access
    approvers = access.allowed_recipients(execution.business, approvers)   # active owners/admins only
    subscriptions = PushSubscription.objects.filter(business=execution.business, user_id__in=approvers)
    if subscription_ids is not None:
        subscriptions = subscriptions.filter(pk__in=subscription_ids)
    spec = registry.get(execution.tool)
    payload = {'title': 'Your AI needs your approval', 'body': f"{spec.name if spec else execution.tool} — review it in AI actions.",
               'urgency': 'MEDIUM', 'url': f"/receptionist.html?business={execution.business_id}&page=settings&settings=actions"}
    delivered, failed = _push_to(list(subscriptions), payload)
    if failed:
        raise self.retry(args=(execution_id,), kwargs={'subscription_ids': failed}, countdown=15 * (2 ** self.request.retries))
    return {'delivered': delivered}


# ── LeadGenius 3.0 Phase 2: follow-up alerts (docs/CRM.md) ─────────────────

@shared_task
def crm_follow_up_alerts():
    """Every 5 minutes (CELERY_BEAT_SCHEDULE): reminders, overdue alerts and
    escalations. Idempotent - each alert is a unique CrmAlert row."""
    from .crm import alerts
    return alerts.scan()


@shared_task
def crm_daily_summaries():
    """Hourly: the daily follow-up summary for businesses that turned it on,
    at their chosen local hour; at most one per person per day."""
    from .crm import alerts
    return {'sent': alerts.daily_summaries()}


@shared_task
def watch_new_installs():
    """Hourly: read the homepage of businesses waiting for their chat to
    appear, so the owner is told as soon as it is on their website
    (install_watch.py)."""
    from . import install_watch
    return install_watch.watch()


@shared_task(ignore_result=True)
def send_install_invite(invite_id, url):
    """Email the install steps to the owner's web person (install_public)."""
    from django.conf import settings as dj_settings
    from django.core.mail import EmailMultiAlternatives
    from . import install_public
    from .models import InstallInvite
    invite = InstallInvite.objects.select_related('business', 'created_by').filter(pk=invite_id).first()
    if invite is None or invite.sent_at:
        return
    subject, text, html = install_public.invite_email(invite, url)
    reply_to = [invite.created_by.email] if invite.created_by and invite.created_by.email else None
    message = EmailMultiAlternatives(subject, text, dj_settings.DEFAULT_FROM_EMAIL, [invite.email], reply_to=reply_to)
    message.attach_alternative(html, 'text/html')
    try:
        message.send()
    except Exception:
        logger.warning('Install invite %s could not be emailed', invite.pk)
        return
    InstallInvite.objects.filter(pk=invite.pk).update(sent_at=timezone.now())


# ── Phase 4: channels (docs/OMNICHANNEL.md) ──────────────────────────────

@shared_task(ignore_result=True)
def channel_turn(message_id, ai=True):
    """Answer a channel message with the same runtime as the widget."""
    from . import chatbot
    from .models import ChatMessage
    message = ChatMessage.objects.select_related('conversation').filter(pk=message_id, role='VISITOR').first()
    if message is None:
        return
    reason = '' if ai else 'channel_ai_off'
    chatbot.route_and_respond(message.conversation, message.text, visitor_message=message, no_ai_reason=reason)


@shared_task(ignore_result=True)
def deliver_message(message_id):
    from .messaging import outbound
    outcome, countdown = outbound.deliver(message_id)
    if outcome == 'retry' and countdown:
        try:
            deliver_message.apply_async(args=[message_id], countdown=countdown)
        except Exception:
            logger.exception('Could not schedule a retry for message %s; the sweep will pick it up', message_id)
    return outcome


@shared_task(ignore_result=True)
def fetch_channel_attachment(attachment_id):
    """Download a file the provider only referenced (WhatsApp media id, a
    Messenger/Instagram/Twilio media URL), check it and store it privately."""
    from .messaging import attachments, credentials, registry
    from .messaging.base import AmbiguousSend, ProviderError
    from .models import MessageAttachment
    row = (MessageAttachment.objects.select_related('message__channel').filter(pk=attachment_id, status='PENDING')
           .first())
    if row is None or row.message.channel is None:
        return
    channel = row.message.channel
    adapter = registry.get(channel.provider)
    try:
        content, content_type, filename = adapter.fetch_attachment(channel, credentials.read(channel), row.external_ref)
    except (ProviderError, AmbiguousSend) as exc:
        row.status, row.reject_reason, row.external_ref = 'FAILED', str(exc)[:200], ''
        row.save(update_fields=['status', 'reject_reason', 'external_ref'])
        return
    if len(content) > attachments.settings.CHANNEL_MAX_ATTACHMENT_BYTES:
        content = content[:attachments.settings.CHANNEL_MAX_ATTACHMENT_BYTES + 1]
    attachments.fill(row, content, content_type, filename)


HEARTBEAT_KEY = 'leadgenius:heartbeat:background'


@shared_task(ignore_result=True)
def heartbeat():
    """Beat queues this every minute and a worker runs it, so a recent
    timestamp proves both are alive (project/health.py reads it). Written
    to the broker's Redis rather than the Django cache, which is per-process
    in development."""
    import time

    import redis
    from django.conf import settings
    client = redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2, socket_timeout=2)
    client.set(HEARTBEAT_KEY, str(int(time.time())), ex=24 * 3600)


@shared_task(ignore_result=True)
def channel_sweep():
    from .messaging import outbound
    return outbound.sweep()


# ── Phase 5: customer experience (docs/CUSTOMER_EXPERIENCE.md) ───────────

@shared_task(ignore_result=True)
def send_customer_sign_in_code(verification_id, portal_url):
    """Generate and send a customer-portal sign-in code. Runs in the
    background so the sign-in answer is the same, and as fast, for known and
    unknown contacts. Only keyed hashes are stored; the code never appears in
    logs or task results."""
    import secrets as _secrets
    from .experience import access
    from .messaging import credentials, registry, verification
    from .messaging.base import AmbiguousSend, Outbound, ProviderError
    from .models import ContactVerification
    row = (ContactVerification.objects.select_related('business', 'contact', 'channel')
           .filter(pk=verification_id, purpose='LOGIN', status='PENDING').first())
    if row is None or row.channel is None or row.channel.status != 'CONNECTED':
        if row is not None:
            row.status, row.send_error = 'NOT_SENT', 'No connected channel'
            row.save(update_fields=['status', 'send_error'])
        return
    code, token = f'{_secrets.randbelow(10 ** 6):06d}', _secrets.token_urlsafe(32)
    row.code_hash, row.token_hash = verification._hash(code), verification._hash(token)
    row.save(update_fields=['code_hash', 'token_hash'])
    minutes = int(verification.CODE_TTL.total_seconds() // 60)
    link = f"{portal_url}{'&' if '?' in portal_url else '?'}signin={token}"
    email_text, sms_text = access.sign_in_text(row.business, code, link, minutes)
    is_email = row.channel.channel_type == 'EMAIL'
    outbound = Outbound(to=row.contact.normalized, text=email_text if is_email else sms_text,
                        subject=f'Your sign-in code for {row.business.name}' if is_email else '')
    try:
        result = registry.get(row.channel.provider).send(row.channel, credentials.read(row.channel), outbound)
    except (ProviderError, AmbiguousSend) as exc:
        row.status, row.send_error = 'NOT_SENT', str(getattr(exc, 'message', exc))[:300]
        row.save(update_fields=['status', 'send_error'])
        logger.warning('Customer sign-in code %s could not be sent', row.pk)
        return
    row.provider_message_id = (result.external_id or '')[:255]
    row.save(update_fields=['provider_message_id'])


@shared_task(ignore_result=True)
def send_customer_notification(notification_id):
    from .experience import notifications
    notifications.deliver(notification_id)
