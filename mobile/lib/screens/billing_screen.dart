// Billing, as on the website's Billing page: where you stand (trial or
// plan, renewal), the plans (each adds features over the one before; every
// plan includes one location), monthly or yearly, a full feature comparison,
// changing plan, payment details, and what this business's plan switches on.
// Payment happens on Stripe's pages in the browser; the server quotes every
// price and never trusts the app's numbers.
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../widgets/app_loader.dart';
import '../widgets/page_help.dart';
import '../services/guide.dart';

const _salesEmail = 'sales@leadgenius.example';

String billingDate(DateTime d) {
  const m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  final l = d.toLocal();
  return '${m[l.month - 1]} ${l.day}, ${l.year}';
}

/// One line for the Account tab: where the subscription stands.
String billingSummary(BillingStatus b) {
  if (b.isActiveSubscription) {
    final end = b.currentPeriodEnd;
    if (b.cancelAtPeriodEnd) return '${b.planDisplay} · ends ${end != null ? billingDate(end) : 'this period'}';
    return '${b.planDisplay} · renews ${end != null ? billingDate(end) : (b.billingInterval == 'year' ? 'yearly' : 'monthly')}';
  }
  if (b.isTrial) return 'Free trial · ${b.trialDaysLeft} day${b.trialDaysLeft == 1 ? '' : 's'} left';
  if (b.trialExpired) return 'Trial ended · choose a plan';
  return 'No plan yet';
}

IconData _planIcon(String fa) => switch (fa.replaceAll('fas ', '').trim()) {
  'fa-bolt' => Icons.bolt_rounded,
  'fa-rocket' => Icons.rocket_launch_rounded,
  'fa-chart-line' => Icons.trending_up_rounded,
  'fa-building' => Icons.apartment_rounded,
  'fa-crown' => Icons.workspace_premium_rounded,
  'fa-gem' => Icons.diamond_rounded,
  _ => Icons.workspace_premium_outlined,
};

class BillingScreen extends StatefulWidget {
  const BillingScreen({super.key, this.loadStatus});

  /// For tests; defaults to the server.
  final Future<BillingStatus> Function()? loadStatus;

  @override
  State<BillingScreen> createState() => _BillingScreenState();
}

class _BillingScreenState extends State<BillingScreen> with WidgetsBindingObserver {
  Future<BillingStatus>? _future;
  bool _checkoutOpened = false;
  bool _busy = false;
  String _interval = 'month';
  bool _intervalSet = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _load();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  // Back from Stripe's page in the browser: show the new state.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed || !_checkoutOpened) return;
    _load();
    // Stripe confirms a payment by webhook, often a few seconds after the
    // customer comes back: look again shortly so the new plan shows.
    for (final wait in const [Duration(seconds: 4), Duration(seconds: 10)]) {
      Future.delayed(wait, () {
        if (mounted) _load();
      });
    }
  }

  void _load() {
    setState(() {
      _future = (widget.loadStatus ?? DashboardApi.instance.billingStatus)();
    });
  }

  Future<void> _refresh() async {
    _load();
    await _future?.catchError((_) => _empty);
  }

  static final _empty = BillingStatus.fromJson({'plans': []});

  void _snack(String text) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));

  Future<void> _contactSales() async {
    final uri = Uri(scheme: 'mailto', path: _salesEmail, query: 'subject=LeadGenius Enterprise plan');
    if (!await launchUrl(uri)) _snack('Write to $_salesEmail');
  }

  Future<void> _choose(BillingStatus b, BillingPlan plan) async {
    if (plan.contactSales) return _contactSales();
    final app = context.read<AppState?>();
    final change = b.isActiveSubscription;
    final result = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: LGColors.surface,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(20))),
      builder: (_) => CheckoutSheet(
        plan: plan,
        plans: b.plans,
        change: change,
        interval: _interval,
        initialLocationCount: change
            ? b.locationCount
            : [
                app?.selectedWorkspace?.billedLocationsUsed ?? 1,
                app?.businesses.length ?? 1,
                1,
              ].reduce((a, c) => a > c ? a : c),
        onContactSales: _contactSales,
      ),
    );
    if (!mounted || result == null) return;
    if (result == 'checkout') {
      setState(() => _checkoutOpened = true);
    } else {
      _snack(result);
      _load();
    }
  }

  Future<void> _paymentDetails() async {
    setState(() => _busy = true);
    try {
      final url = await DashboardApi.instance.billingPortalUrl();
      _checkoutOpened = true;
      if (!await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication)) _snack('Could not open the browser.');
    } on ApiException catch (e) {
      _snack(e.message);
    } catch (_) {
      _snack('Could not reach the server.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _cancel() async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (d) => AlertDialog(
        title: const Text('Cancel subscription?'),
        content: const Text(
          'Your account and all data stay. The plan just won’t renew, and you keep access until the end of this billing period.',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('Keep plan')),
          TextButton(
            onPressed: () => Navigator.pop(d, true),
            child: const Text('Cancel subscription', style: TextStyle(color: LGColors.danger)),
          ),
        ],
      ),
    );
    if (ok != true) return;
    await _act(
      DashboardApi.instance.cancelSubscription,
      'Your plan won’t renew. You keep access until the period ends.',
    );
  }

  Future<void> _act(Future<void> Function() call, String done) async {
    setState(() => _busy = true);
    try {
      await call();
      _snack(done);
      _load();
    } on ApiException catch (e) {
      _snack(e.message);
    } catch (_) {
      _snack('Could not reach the server.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ws = context.watch<AppState?>()?.selectedWorkspace;
    return Scaffold(
      appBar: AppBar(
        title: Text('Billing', style: LGText.orbitron(size: 16)),
        actions: const [PageHelpButton('billing')],
      ),
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: _refresh,
          child: FutureBuilder<BillingStatus>(
            future: _future,
            builder: (context, snap) {
              if (snap.connectionState != ConnectionState.done) {
                return const Center(child: AppLoader(color: LGColors.cyan));
              }
              if (snap.hasError || snap.data == null) {
                return ListView(
                  padding: const EdgeInsets.all(24),
                  children: [
                    LGEmptyState(
                      icon: Icons.cloud_off_rounded,
                      title: 'Billing didn’t load',
                      subtitle: snap.error is ApiException
                          ? (snap.error as ApiException).message
                          : 'Pull down to try again.',
                    ),
                  ],
                );
              }
              final b = snap.data!;
              if (!_intervalSet && b.billingInterval != null) {
                _interval = b.billingInterval!;
                _intervalSet = true;
              }
              return ListView(
                key: const ValueKey('billing-list'),
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 40),
                children: [
                  if (_checkoutOpened && !b.isActiveSubscription) ...[
                    _Notice(
                      icon: Icons.open_in_browser_rounded,
                      color: LGColors.cyan,
                      text:
                          'Finish paying on the Stripe page in your browser. Your plan shows here as soon as it’s confirmed.',
                      action: 'Check now',
                      onAction: _load,
                    ),
                    const SizedBox(height: 12),
                  ],
                  _StatusCard(billing: b, billedLocations: ws?.billedLocationsUsed),
                  const SizedBox(height: 24),
                  if (b.pastDue) ...[
                    _Notice(
                      icon: Icons.warning_amber_rounded,
                      color: LGColors.warning,
                      text:
                          'Your last payment didn’t go through. Stripe will try again. Update your card so nothing is interrupted.',
                      action: 'Update card',
                      onAction: _paymentDetails,
                    ),
                    const SizedBox(height: 16),
                  ],
                  GuideTarget(
                    'billing.plans',
                    child: _Heading(
                      'Choose a plan',
                      'Prices in Australian dollars. Every plan includes one location. Change or cancel any time.',
                    ),
                  ),
                  const SizedBox(height: 12),
                  _IntervalSwitch(value: _interval, onChanged: (v) => setState(() => _interval = v)),
                  const SizedBox(height: 12),
                  for (final p in b.plans) ...[
                    _PlanCard(
                      plan: p,
                      interval: _interval,
                      current: b.plan == p.id && b.isActiveSubscription && (b.billingInterval ?? 'month') == _interval,
                      action: !b.isActiveSubscription
                          ? 'Choose ${p.label}'
                          : b.plan == p.id
                          ? 'Switch to ${_interval == 'year' ? 'yearly' : 'monthly'}'
                          : (_rank(p.id) > _rank(b.plan) ? 'Upgrade to ${p.label}' : 'Switch to ${p.label}'),
                      onChoose: () => _choose(b, p),
                    ),
                    const SizedBox(height: 12),
                  ],
                  if (b.plans.isNotEmpty) ...[
                    _CompareTable(plans: b.plans, current: b.isActiveSubscription ? b.plan : null),
                    const SizedBox(height: 24),
                  ],
                  if (b.isActiveSubscription) ...[
                    _Heading('Your subscription', null),
                    const SizedBox(height: 10),
                    _ManageCard(
                      billing: b,
                      busy: _busy,
                      onPaymentDetails: b.hasPaymentDetails ? _paymentDetails : null,
                      onCancel: _cancel,
                      onResume: () =>
                          _act(DashboardApi.instance.resumeSubscription, 'Your subscription will carry on.'),
                    ),
                    const SizedBox(height: 24),
                  ],
                  if (ws != null && ws.capabilities.isNotEmpty) ...[
                    _Heading('What’s in your plan', '${ws.planLabel} plan · ${ws.businessName}'),
                    const SizedBox(height: 10),
                    _PlanContents(workspace: ws, plans: b.plans),
                    const SizedBox(height: 24),
                  ],
                  _HowBillingWorks(),
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}

int _rank(String? id) => const ['starter', 'growth', 'scale', 'enterprise'].indexOf(id ?? '');

class _IntervalSwitch extends StatelessWidget {
  const _IntervalSwitch({required this.value, required this.onChanged});
  final String value;
  final ValueChanged<String> onChanged;
  @override
  Widget build(BuildContext context) => SizedBox(
    width: double.infinity,
    child: SegmentedButton<String>(
      key: const Key('billing-interval'),
      showSelectedIcon: false,
      segments: [
        const ButtonSegment(value: 'month', label: Text('Monthly')),
        ButtonSegment(
          value: 'year',
          label: FittedBox(
            fit: BoxFit.scaleDown,
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('Yearly'),
                const SizedBox(width: 6),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                    color: LGColors.green.withValues(alpha: .16),
                    borderRadius: BorderRadius.circular(99),
                  ),
                  child: Text(
                    '2 months free',
                    style: LGText.inter(size: 10, weight: FontWeight.w800, color: LGColors.green),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
      selected: {value},
      onSelectionChanged: (v) => onChanged(v.first),
    ),
  );
}

class _Heading extends StatelessWidget {
  const _Heading(this.title, this.subtitle);
  final String title;
  final String? subtitle;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(title, style: LGText.inter(size: 17, weight: FontWeight.w800)),
      if (subtitle != null) ...[
        const SizedBox(height: 3),
        Text(subtitle!, style: LGText.inter(size: 12, color: LGColors.textMuted)),
      ],
    ],
  );
}

class _Notice extends StatelessWidget {
  const _Notice({required this.icon, required this.color, required this.text, this.action, this.onAction});
  final IconData icon;
  final Color color;
  final String text;
  final String? action;
  final VoidCallback? onAction;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.fromLTRB(12, 10, 6, 10),
    decoration: BoxDecoration(
      color: color.withValues(alpha: .08),
      borderRadius: BorderRadius.circular(14),
      border: Border.all(color: color.withValues(alpha: .3)),
    ),
    child: Row(
      children: [
        Icon(icon, color: color, size: 20),
        const SizedBox(width: 10),
        Expanded(child: Text(text, style: LGText.inter(size: 12.5, height: 1.35))),
        if (action != null) TextButton(onPressed: onAction, child: Text(action!)),
      ],
    ),
  );
}

/// Where the subscription stands, as the billing status reports it.
class _StatusCard extends StatelessWidget {
  const _StatusCard({required this.billing, this.billedLocations});
  final BillingStatus billing;
  final int? billedLocations;

  @override
  Widget build(BuildContext context) {
    final b = billing;
    final (IconData icon, Color color, String title, String line) = b.isActiveSubscription
        ? (
            b.cancelAtPeriodEnd ? Icons.event_busy_rounded : Icons.workspace_premium_rounded,
            b.cancelAtPeriodEnd ? LGColors.warning : LGColors.green,
            '${b.planDisplay} plan',
            b.cancelAtPeriodEnd
                ? 'Ends ${b.currentPeriodEnd != null ? billingDate(b.currentPeriodEnd!) : 'at the end of this period'}. Resume any time before then.'
                : 'Renews ${b.currentPeriodEnd != null ? billingDate(b.currentPeriodEnd!) : 'automatically each month'}.',
          )
        : b.isTrial
        ? (
            Icons.hourglass_top_rounded,
            LGColors.cyan,
            'Free trial',
            '${b.trialDaysLeft} day${b.trialDaysLeft == 1 ? '' : 's'} left${b.trialEndsAt != null ? ' · ends ${billingDate(b.trialEndsAt!)}' : ''}. Pick a plan before it ends.',
          )
        : b.trialExpired
        ? (
            Icons.hourglass_bottom_rounded,
            LGColors.danger,
            'Your free trial has ended',
            'Choose a plan to keep your AI receptionist live.',
          )
        : (
            Icons.rocket_launch_rounded,
            LGColors.purple,
            'No plan yet',
            'Pick a plan below to launch your AI receptionist.',
          );

    return Container(
      decoration: BoxDecoration(
        gradient: LGColors.accentGradient,
        borderRadius: BorderRadius.circular(20),
        boxShadow: [BoxShadow(color: color.withValues(alpha: .18), blurRadius: 24, offset: const Offset(0, 6))],
      ),
      padding: const EdgeInsets.all(1.3),
      child: Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(19),
          gradient: const LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xFF0E1A33), Color(0xFF120F2B)],
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Container(
                  width: 44,
                  height: 44,
                  decoration: BoxDecoration(
                    color: color.withValues(alpha: .15),
                    borderRadius: BorderRadius.circular(13),
                  ),
                  child: Icon(icon, color: color, size: 23),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        title,
                        key: const ValueKey('billing-status-title'),
                        style: LGText.inter(size: 18, weight: FontWeight.w800, color: Colors.white),
                      ),
                      const SizedBox(height: 3),
                      Text(line, style: LGText.inter(size: 12.5, color: LGColors.textMuted, height: 1.35)),
                    ],
                  ),
                ),
              ],
            ),
            if (b.isTrial) ...[
              const SizedBox(height: 14),
              ClipRRect(
                borderRadius: BorderRadius.circular(4),
                child: LinearProgressIndicator(
                  minHeight: 6,
                  // Same scale as the website: a 30-day bar.
                  value: (b.trialDaysLeft / 30).clamp(0.0, 1.0),
                  backgroundColor: Colors.white.withValues(alpha: .08),
                  color: b.trialDaysLeft <= 3 ? LGColors.warning : LGColors.cyan,
                ),
              ),
            ],
            const SizedBox(height: 14),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (b.isTrial || b.trialExpired)
                  _Chip(
                    Icons.store_mall_directory_outlined,
                    'Trial: ${b.trialMaxLocations} location${b.trialMaxLocations == 1 ? '' : 's'} · ${b.trialMaxBots} AI receptionist${b.trialMaxBots == 1 ? '' : 's'}',
                  ),
                if (b.isActiveSubscription)
                  _Chip(
                    Icons.location_on_outlined,
                    '${b.locationCount} location${b.locationCount == 1 ? '' : 's'} on your plan',
                  ),
                if (billedLocations != null)
                  _Chip(
                    Icons.receipt_long_outlined,
                    '$billedLocations location${billedLocations == 1 ? '' : 's'} in use',
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _Chip extends StatelessWidget {
  const _Chip(this.icon, this.text);
  final IconData icon;
  final String text;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
    decoration: BoxDecoration(
      color: Colors.white.withValues(alpha: .05),
      borderRadius: BorderRadius.circular(999),
      border: Border.all(color: Colors.white.withValues(alpha: .08)),
    ),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 14, color: LGColors.textMuted),
        const SizedBox(width: 6),
        Flexible(
          child: Text(text, style: LGText.inter(size: 11.5, weight: FontWeight.w600)),
        ),
      ],
    ),
  );
}

class _PlanCard extends StatelessWidget {
  const _PlanCard({
    required this.plan,
    required this.current,
    required this.onChoose,
    this.interval = 'month',
    String? action,
  }) : action = action ?? 'Choose';
  final BillingPlan plan;
  final bool current;
  final VoidCallback onChoose;
  final String interval, action;

  @override
  Widget build(BuildContext context) {
    final p = plan;
    final highlight = current || p.popular;
    final accent = current ? LGColors.green : LGColors.cyan;
    final card = Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: LGColors.surface,
        borderRadius: BorderRadius.circular(highlight ? 17 : 18),
        border: highlight ? null : Border.all(color: LGColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  color: accent.withValues(alpha: .13),
                  borderRadius: BorderRadius.circular(11),
                ),
                child: Icon(_planIcon(p.icon), size: 19, color: accent),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(p.label, style: LGText.inter(size: 16, weight: FontWeight.w800)),
              ),
              if (current)
                const LGStatusPill(label: 'Current plan', color: LGColors.green)
              else if (p.popular)
                const LGStatusPill(label: 'Most popular', color: LGColors.pink),
            ],
          ),
          if (p.tagline.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(p.tagline, style: LGText.inter(size: 12.5, color: LGColors.textMuted, height: 1.35)),
          ],
          const SizedBox(height: 12),
          FittedBox(
            fit: BoxFit.scaleDown,
            alignment: Alignment.bottomLeft,
            child: Text(
              p.priceFor(interval),
              key: ValueKey('price-${p.id}'),
              style: LGText.inter(size: 26, weight: FontWeight.w800, color: Colors.white, height: 1.1),
            ),
          ),
          const SizedBox(height: 2),
          Text(
            p.contactSales
                ? 'Talk to us'
                : (interval == 'year' ? '${p.priceYearDisplay} billed yearly' : 'billed monthly'),
            style: LGText.inter(size: 12, color: LGColors.textMuted),
          ),
          const SizedBox(height: 12),
          _Fact(
            Icons.location_on_outlined,
            p.contactSales
                ? '${p.minLocations}+ locations'
                : p.maxLocations == 1
                ? '1 location'
                : 'Up to ${p.maxLocations} locations${p.extraLocationDisplay != null ? ' · +${p.extraLocationDisplay} each after the first' : ''}',
          ),
          _Fact(
            Icons.smart_toy_outlined,
            p.aiConversationsMax != null ? '${_thousands(p.aiConversationsMax!)} AI chats a month' : 'Custom AI usage',
          ),
          _Fact(
            Icons.group_outlined,
            p.teamSeatsMax != null ? 'Up to ${p.teamSeatsMax} team seats' : 'Custom team seats',
          ),
          if (p.features.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              p.includesLabel ?? 'Includes',
              style: LGText.inter(size: 11, weight: FontWeight.w700, color: LGColors.textMuted),
            ),
            const SizedBox(height: 6),
            for (final f in p.features)
              Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 1),
                      child: Icon(Icons.check_rounded, size: 15, color: accent),
                    ),
                    const SizedBox(width: 8),
                    Expanded(child: Text(f, style: LGText.inter(size: 12.5, height: 1.3))),
                  ],
                ),
              ),
          ],
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: current
                ? OutlinedButton.icon(
                    onPressed: null,
                    icon: const Icon(Icons.check_circle_rounded, color: LGColors.green, size: 18),
                    label: const Text('Your plan'),
                  )
                : p.contactSales
                ? OutlinedButton.icon(
                    onPressed: onChoose,
                    icon: const Icon(Icons.mail_outline_rounded, size: 18),
                    label: const Text('Contact sales'),
                  )
                : p.popular || action.startsWith('Upgrade')
                ? GradientButton(label: action.toUpperCase(), height: 44, onPressed: onChoose)
                : OutlinedButton(onPressed: onChoose, child: Text(action)),
          ),
        ],
      ),
    );
    if (!highlight) return card;
    return Container(
      decoration: BoxDecoration(
        gradient: current ? const LinearGradient(colors: [LGColors.green, LGColors.cyan]) : LGColors.accentGradient,
        borderRadius: BorderRadius.circular(18),
        boxShadow: [BoxShadow(color: accent.withValues(alpha: .15), blurRadius: 20)],
      ),
      padding: const EdgeInsets.all(1.3),
      child: card,
    );
  }
}

String _thousands(int n) {
  final s = '$n';
  final b = StringBuffer();
  for (var i = 0; i < s.length; i++) {
    if (i > 0 && (s.length - i) % 3 == 0) b.write(',');
    b.write(s[i]);
  }
  return b.toString();
}

class _Fact extends StatelessWidget {
  const _Fact(this.icon, this.text);
  final IconData icon;
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 6),
    child: Row(
      children: [
        Icon(icon, size: 16, color: LGColors.textMuted),
        const SizedBox(width: 8),
        Expanded(
          child: Text(text, style: LGText.inter(size: 13, weight: FontWeight.w600)),
        ),
      ],
    ),
  );
}

/// Every feature line, and which plans include it (a plan has everything
/// in the plans before it, as the server describes).
class _CompareTable extends StatelessWidget {
  const _CompareTable({required this.plans, this.current});
  final List<BillingPlan> plans;
  final String? current;

  @override
  Widget build(BuildContext context) {
    final rows = <(String, int)>[];
    for (var i = 0; i < plans.length; i++) {
      for (final f in plans[i].features) {
        if (!rows.any((r) => r.$1 == f)) rows.add((f, i));
      }
    }
    return Container(
      decoration: BoxDecoration(
        color: LGColors.surface,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: LGColors.border),
      ),
      child: ExpansionTile(
        shape: const Border(),
        collapsedShape: const Border(),
        leading: const Icon(Icons.table_chart_outlined, color: LGColors.cyan),
        title: Text('Compare all features', style: LGText.inter(size: 14, weight: FontWeight.w700)),
        subtitle: Text(
          '${rows.length} features across ${plans.length} plans',
          style: LGText.inter(size: 11.5, color: LGColors.textMuted),
        ),
        childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
        children: [
          Table(
            columnWidths: {
              0: const FlexColumnWidth(2.4),
              for (var i = 1; i <= plans.length; i++) i: const FlexColumnWidth(1),
            },
            defaultVerticalAlignment: TableCellVerticalAlignment.middle,
            children: [
              TableRow(
                decoration: const BoxDecoration(
                  border: Border(bottom: BorderSide(color: LGColors.border)),
                ),
                children: [
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    child: Text(
                      'Feature',
                      style: LGText.inter(size: 11, weight: FontWeight.w700, color: LGColors.textMuted),
                    ),
                  ),
                  for (final p in plans)
                    Text(
                      p.label,
                      textAlign: TextAlign.center,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: LGText.inter(
                        size: 10.5,
                        weight: FontWeight.w800,
                        color: p.id == current
                            ? LGColors.green
                            : p.popular
                            ? LGColors.cyan
                            : LGColors.textPrimary,
                      ),
                    ),
                ],
              ),
              for (final r in rows)
                TableRow(
                  decoration: BoxDecoration(
                    border: Border(bottom: BorderSide(color: Colors.white.withValues(alpha: .04))),
                  ),
                  children: [
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Text(r.$1, style: LGText.inter(size: 12, height: 1.25)),
                    ),
                    for (var i = 0; i < plans.length; i++)
                      Center(
                        child: i >= r.$2
                            ? Icon(
                                Icons.check_rounded,
                                size: 17,
                                color: plans[i].id == current ? LGColors.green : LGColors.cyan,
                                semanticLabel: 'Included',
                              )
                            : Text(
                                '—',
                                semanticsLabel: 'Not included',
                                style: LGText.inter(size: 12, color: LGColors.textMuted),
                              ),
                      ),
                  ],
                ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ManageCard extends StatelessWidget {
  const _ManageCard({
    required this.billing,
    required this.busy,
    required this.onCancel,
    required this.onResume,
    this.onPaymentDetails,
  });
  final BillingStatus billing;
  final bool busy;
  final VoidCallback onCancel, onResume;
  final VoidCallback? onPaymentDetails;

  @override
  Widget build(BuildContext context) {
    final end = billing.currentPeriodEnd != null ? billingDate(billing.currentPeriodEnd!) : 'the end of this period';
    final resuming = billing.cancelAtPeriodEnd;
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: LGColors.surface,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: LGColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _Row('Plan', billing.planDisplay),
          _Row('Billed', billing.billingInterval == 'year' ? 'Yearly' : 'Monthly'),
          _Row('Locations', '${billing.locationCount}'),
          _Row(resuming ? 'Ends' : 'Next renewal', end),
          if (onPaymentDetails != null) ...[
            const SizedBox(height: 10),
            SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                key: const Key('payment-details'),
                onPressed: busy ? null : onPaymentDetails,
                icon: const Icon(Icons.credit_card_rounded, size: 18),
                label: const Text('Payment details and invoices'),
              ),
            ),
          ],
          const SizedBox(height: 10),
          Text(
            resuming
                ? 'Your plan is set to end on $end. Resuming undoes that and nothing else changes.'
                : 'Cancelling keeps your account and all data; the plan just won’t renew. You keep access until $end.',
            style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4),
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: resuming
                ? GradientButton(label: 'RESUME SUBSCRIPTION', loading: busy, onPressed: busy ? null : onResume)
                : OutlinedButton(
                    onPressed: busy ? null : onCancel,
                    style: OutlinedButton.styleFrom(foregroundColor: LGColors.danger),
                    child: Text(busy ? 'Cancelling…' : 'Cancel subscription'),
                  ),
          ),
        ],
      ),
    );
  }
}

class _Row extends StatelessWidget {
  const _Row(this.label, this.value);
  final String label, value;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 4),
    child: Row(
      children: [
        Text(label, style: LGText.inter(size: 12.5, color: LGColors.textMuted)),
        const Spacer(),
        Text(value, style: LGText.inter(size: 13, weight: FontWeight.w700)),
      ],
    ),
  );
}

/// What this business's plan switches on, what a higher plan adds, and
/// what is coming later on every plan.
class _PlanContents extends StatelessWidget {
  const _PlanContents({required this.workspace, required this.plans});
  final Workspace workspace;
  final List<BillingPlan> plans;

  String _upgradeTag(CapabilityInfo c) {
    if (c.upgradePlans.isEmpty) return 'Upgrade';
    BillingPlan? plan;
    for (final p in plans) {
      if (p.id == c.upgradePlans.first) plan = p;
    }
    if (plan == null) return 'Upgrade';
    return c.upgradePlans.length > 1 ? '${plan.label} and up' : '${plan.label} plan';
  }

  @override
  Widget build(BuildContext context) {
    final caps = workspace.capabilities;
    final included = caps.where((c) => c.entitled).toList();
    final locked = caps.where((c) => c.locked).toList();
    final later = caps
        .where((c) => c.planned && (c.industries.isEmpty || c.industries.contains(workspace.industry)))
        .toList();
    return Container(
      decoration: BoxDecoration(
        color: LGColors.surface,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: LGColors.border),
      ),
      child: Column(
        children: [
          ExpansionTile(
            shape: const Border(),
            collapsedShape: const Border(),
            leading: _dot(Icons.check_rounded, LGColors.green),
            title: Text(
              '${included.length} features switched on',
              style: LGText.inter(size: 14, weight: FontWeight.w700),
            ),
            subtitle: Text(
              included.take(3).map((c) => c.name).join(', ') + (included.length > 3 ? ' and more' : ''),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: LGText.inter(size: 11.5, color: LGColors.textMuted),
            ),
            childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
            children: [
              for (final c in included)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 4),
                  child: Row(
                    children: [
                      const Icon(Icons.check_rounded, size: 15, color: LGColors.green),
                      const SizedBox(width: 8),
                      Expanded(child: Text(c.name, style: LGText.inter(size: 12.5))),
                    ],
                  ),
                ),
            ],
          ),
          for (final c in locked) ...[
            const Divider(height: 1, color: LGColors.border),
            ListTile(
              leading: _dot(Icons.lock_outline_rounded, LGColors.textMuted),
              title: Text(c.name, style: LGText.inter(size: 13.5, weight: FontWeight.w700)),
              subtitle: Text(
                c.description,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: LGText.inter(size: 11.5, color: LGColors.textMuted),
              ),
              trailing: Tooltip(
                message: c.upgradeMessage.isNotEmpty ? c.upgradeMessage : c.message,
                child: LGStatusPill(label: _upgradeTag(c), color: LGColors.purple),
              ),
            ),
          ],
          if (later.isNotEmpty) ...[
            const Divider(height: 1, color: LGColors.border),
            Padding(
              padding: const EdgeInsets.all(14),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.schedule_rounded, size: 16, color: LGColors.textMuted),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      'Coming later, on no plan yet: ${later.map((c) => c.name).join(', ')}.',
                      style: LGText.inter(size: 11.5, color: LGColors.textMuted, height: 1.4),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _dot(IconData icon, Color color) => Container(
    width: 32,
    height: 32,
    decoration: BoxDecoration(color: color.withValues(alpha: .13), shape: BoxShape.circle),
    child: Icon(icon, size: 16, color: color),
  );
}

class _HowBillingWorks extends StatelessWidget {
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(14),
    decoration: BoxDecoration(
      color: Colors.white.withValues(alpha: .03),
      borderRadius: BorderRadius.circular(14),
      border: Border.all(color: LGColors.border),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('How billing works', style: LGText.inter(size: 13, weight: FontWeight.w700)),
        const SizedBox(height: 8),
        for (final line in const [
          'Billed monthly or yearly through Stripe, in Australian dollars. Renews automatically until you cancel.',
          'Each plan adds features to the one before. Every plan includes one location; more are an add-on.',
          'Adding a location or changing plan shows you the new price before anything changes.',
          'Cancel any time; you keep access until the end of the period.',
        ])
          Padding(
            padding: const EdgeInsets.only(bottom: 5),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Padding(
                  padding: EdgeInsets.only(top: 6),
                  child: Icon(Icons.circle, size: 5, color: LGColors.textMuted),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(line, style: LGText.inter(size: 12, color: LGColors.textMuted, height: 1.4)),
                ),
              ],
            ),
          ),
        const SizedBox(height: 4),
        Wrap(
          spacing: 4,
          children: [
            TextButton(
              onPressed: () =>
                  launchUrl(Uri.parse('${ApiClient.baseUrl}/terms.html'), mode: LaunchMode.externalApplication),
              child: const Text('Terms of Service'),
            ),
            TextButton(
              onPressed: () => launchUrl(Uri(scheme: 'mailto', path: _salesEmail, query: 'subject=Billing question')),
              child: const Text('Billing question?'),
            ),
          ],
        ),
      ],
    ),
  );
}

/// A first subscription (pick locations and monthly/yearly, see the server's
/// price, agree to the terms, pay on Stripe's page) or a change to the
/// current one (the server quotes the change; nothing is charged until the
/// owner confirms). Pops 'checkout' after opening Stripe, or the server's
/// confirmation text after a change.
class CheckoutSheet extends StatefulWidget {
  const CheckoutSheet({
    super.key,
    required this.plan,
    required this.initialLocationCount,
    this.onContactSales,
    this.plans = const [],
    this.change = false,
    this.interval = 'month',
  });
  final BillingPlan plan;
  final List<BillingPlan> plans;
  final int initialLocationCount;
  final VoidCallback? onContactSales;
  final bool change;
  final String interval;

  @override
  State<CheckoutSheet> createState() => _CheckoutSheetState();
}

class _CheckoutSheetState extends State<CheckoutSheet> {
  late BillingPlan _plan = widget.plan;
  late final int _min = widget.initialLocationCount.clamp(1, 999);
  late int _count = _min;
  late String _interval = widget.interval;
  BillingQuote? _quote;
  String? _quoteError, _error, _suggest;
  bool _loadingQuote = true, _agreed = false, _starting = false;
  int _request = 0;

  int get _max => _plan.maxLocations ?? 1;

  @override
  void initState() {
    super.initState();
    _loadQuote();
  }

  Future<void> _loadQuote() async {
    final mine = ++_request;
    setState(() {
      _loadingQuote = true;
      _quoteError = null;
      _suggest = null;
    });
    try {
      final q = widget.change
          ? await DashboardApi.instance.changePlan(_plan.id, interval: _interval)
          : await DashboardApi.instance.billingQuote(_count, plan: _plan.id, interval: _interval);
      if (!mounted || mine != _request) return;
      setState(() => _quote = q);
    } on BillingChoiceException catch (e) {
      if (mounted && mine == _request) {
        setState(() {
          _quote = null;
          _quoteError = e.message;
          _suggest = e.suggestedPlan;
        });
      }
    } on ApiException catch (e) {
      if (mounted && mine == _request) setState(() => _quoteError = e.message);
    } catch (_) {
      if (mounted && mine == _request) setState(() => _quoteError = 'Could not calculate a price.');
    } finally {
      if (mounted && mine == _request) setState(() => _loadingQuote = false);
    }
  }

  void _change(int d) {
    setState(() => _count = (_count + d).clamp(_min, _max < _min ? _min : _max));
    _loadQuote();
  }

  void _switchPlan(String id) {
    final next = widget.plans.where((p) => p.id == id).firstOrNull;
    if (next == null) return;
    setState(() {
      _plan = next;
      _count = _count.clamp(_min, (next.maxLocations ?? 1) < _min ? _min : (next.maxLocations ?? 1));
    });
    _loadQuote();
  }

  Future<void> _confirm() async {
    final q = _quote;
    if (q == null || q.contactSalesRequired || (!widget.change && !_agreed)) return;
    setState(() {
      _starting = true;
      _error = null;
    });
    try {
      if (widget.change) {
        await DashboardApi.instance.changePlan(_plan.id, interval: _interval, confirmed: true);
        if (mounted) {
          Navigator.of(
            context,
          ).pop('You’re now on ${_plan.label}, billed ${_interval == 'year' ? 'yearly' : 'monthly'}.');
        }
      } else {
        final url = await DashboardApi.instance.createCheckout(
          _plan.id,
          locationCount: _count,
          interval: _interval,
          termsAccepted: true,
        );
        await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
        if (mounted) Navigator.of(context).pop('checkout');
      }
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } catch (_) {
      setState(() => _error = widget.change ? 'Could not change your plan.' : 'Could not start checkout.');
    } finally {
      if (mounted) setState(() => _starting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final q = _quote;
    final sales = q?.contactSalesRequired == true;
    final suggested = widget.plans.where((p) => p.id == _suggest).firstOrNull;
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 8, 20, MediaQuery.of(context).viewInsets.bottom + 20),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Center(
              child: Container(
                width: 38,
                height: 4,
                margin: const EdgeInsets.only(bottom: 16),
                decoration: BoxDecoration(color: Colors.white24, borderRadius: BorderRadius.circular(2)),
              ),
            ),
            Text(
              widget.change ? 'CHANGE PLAN' : 'SUBSCRIBE',
              style: LGText.inter(size: 11, weight: FontWeight.w800, color: LGColors.cyan).copyWith(letterSpacing: 1),
            ),
            const SizedBox(height: 2),
            Text(_plan.label, style: LGText.orbitron(size: 18)),
            const SizedBox(height: 14),
            _IntervalSwitch(
              value: _interval,
              onChanged: (v) {
                setState(() => _interval = v);
                _loadQuote();
              },
            ),
            if (!widget.change && _max > 1) ...[
              const SizedBox(height: 14),
              Text('How many locations?', style: LGText.inter(size: 13, color: LGColors.textMuted)),
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(6),
                decoration: BoxDecoration(color: LGColors.surfaceAlt, borderRadius: BorderRadius.circular(14)),
                child: Row(
                  children: [
                    IconButton.filledTonal(
                      tooltip: 'Fewer locations',
                      onPressed: _count <= _min ? null : () => _change(-1),
                      icon: const Icon(Icons.remove_rounded),
                    ),
                    Expanded(
                      child: Text(
                        '$_count location${_count == 1 ? '' : 's'}',
                        textAlign: TextAlign.center,
                        style: LGText.inter(size: 16, weight: FontWeight.w800),
                      ),
                    ),
                    IconButton.filledTonal(
                      tooltip: 'More locations',
                      onPressed: _count >= _max ? null : () => _change(1),
                      icon: const Icon(Icons.add_rounded),
                    ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 16),
            if (_loadingQuote && q == null && _quoteError == null)
              const Padding(
                padding: EdgeInsets.all(16),
                child: Center(child: AppLoader(compact: true, color: LGColors.cyan)),
              )
            else if (_quoteError != null) ...[
              Text(_quoteError!, style: LGText.inter(size: 12.5, color: LGColors.danger, height: 1.4)),
              if (suggested != null) ...[
                const SizedBox(height: 10),
                OutlinedButton(onPressed: () => _switchPlan(suggested.id), child: Text('See ${suggested.label}')),
              ],
            ] else if (sales) ...[
              Text(
                'More than 20 locations needs a custom plan.',
                style: LGText.inter(size: 13.5, weight: FontWeight.w600),
              ),
              const SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: OutlinedButton.icon(
                  onPressed: () {
                    Navigator.of(context).pop();
                    widget.onContactSales?.call();
                  },
                  icon: const Icon(Icons.mail_outline_rounded),
                  label: const Text('Contact sales'),
                ),
              ),
            ] else if (q != null) ...[
              AnimatedOpacity(
                opacity: _loadingQuote ? .4 : 1,
                duration: const Duration(milliseconds: 150),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      q.priceDisplay,
                      key: const ValueKey('checkout-price'),
                      style: LGText.inter(size: 30, weight: FontWeight.w800, color: LGColors.cyan),
                    ),
                    if (q.interval == 'year' && q.monthlyEquivalentDisplay != null)
                      Text(
                        'That’s ${q.monthlyEquivalentDisplay} — you save ${q.yearlySavingDisplay} a year.',
                        style: LGText.inter(size: 12.5, color: LGColors.green),
                      ),
                    const SizedBox(height: 8),
                    _Fact(Icons.location_on_outlined, '${q.locationCount} location${q.locationCount == 1 ? '' : 's'}'),
                    if (q.aiConversationsMax != null)
                      _Fact(Icons.smart_toy_outlined, 'Up to ${_thousands(q.aiConversationsMax!)} AI chats a month'),
                    if (q.teamSeatsMax != null) _Fact(Icons.group_outlined, 'Up to ${q.teamSeatsMax} team seats'),
                    const SizedBox(height: 8),
                    Text(
                      widget.change
                          ? 'The change applies now. Stripe credits what’s left of your current period and charges the difference on your next invoice.'
                          : 'Billed ${q.interval == 'year' ? 'yearly' : 'monthly'} in Australian dollars. Renews automatically until you cancel; cancel any time before the next billing date.',
                      style: LGText.inter(size: 11.5, color: LGColors.textMuted, height: 1.4),
                    ),
                  ],
                ),
              ),
              if (!widget.change) ...[
                const SizedBox(height: 12),
                InkWell(
                  onTap: () => setState(() => _agreed = !_agreed),
                  borderRadius: BorderRadius.circular(10),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Checkbox(value: _agreed, onChanged: (v) => setState(() => _agreed = v ?? false)),
                      Expanded(
                        child: Padding(
                          padding: const EdgeInsets.only(top: 12),
                          child: Text.rich(
                            TextSpan(
                              children: [
                                const TextSpan(text: 'I agree to the '),
                                WidgetSpan(
                                  alignment: PlaceholderAlignment.baseline,
                                  baseline: TextBaseline.alphabetic,
                                  child: GestureDetector(
                                    onTap: () => launchUrl(
                                      Uri.parse('${ApiClient.baseUrl}/terms.html'),
                                      mode: LaunchMode.externalApplication,
                                    ),
                                    child: Text(
                                      'Terms of Service',
                                      style: LGText.inter(size: 12.5, color: LGColors.cyan, weight: FontWeight.w700),
                                    ),
                                  ),
                                ),
                                const TextSpan(text: ' and acknowledge the Privacy Policy.'),
                              ],
                            ),
                            style: LGText.inter(size: 12.5),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
              if (_error != null) ...[
                const SizedBox(height: 6),
                Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
              ],
              const SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: GradientButton(
                  label: '${widget.change ? 'CONFIRM' : 'SUBSCRIBE'} · ${q.priceDisplay.toUpperCase()}',
                  loading: _starting,
                  onPressed: (widget.change || _agreed) && !_loadingQuote ? _confirm : null,
                ),
              ),
              if (!widget.change) ...[
                const SizedBox(height: 6),
                Center(
                  child: Text(
                    'You’ll pay on Stripe’s secure page.',
                    style: LGText.inter(size: 11, color: LGColors.textMuted),
                  ),
                ),
              ],
            ],
          ],
        ),
      ),
    );
  }
}
