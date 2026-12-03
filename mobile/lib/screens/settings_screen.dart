import 'package:leadgenius_mobile/widgets/app_loader.dart';
// Mirrors receptionist.html's Settings + Billing pages: change password,
// active sessions, team, the per-business push-notification urgency
// threshold, and billing/plan status - same endpoints, real data.
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../services/session.dart';
import '../state/app_state.dart';
import '../theme.dart';
import '../home_shell.dart' show BusinessPickerButton;
import 'ai_actions_screen.dart';
import 'agents_screen.dart';
import 'business_setup_screen.dart';
import 'ai_settings_screen.dart';
import 'splash_screen.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  Future<List<UserSession>>? _sessionsFuture;
  Future<List<TeamMember>>? _teamFuture;
  Future<BillingStatus>? _billingFuture;
  int? _tenantId;
  String? _username;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    _tenantId = await Session.instance.currentTenantId();
    _username = await Session.instance.currentUsername();
    if (!mounted) return;
    setState(() {
      _sessionsFuture = DashboardApi.instance.listSessions();
      _billingFuture = DashboardApi.instance.billingStatus();
      if (_tenantId != null) {
        _teamFuture = DashboardApi.instance.listTeam(_tenantId!);
      }
    });
  }

  Future<void> _signOut() async {
    await Session.instance.signOut();
    if (!mounted) return;
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => const SplashScreen()),
      (route) => false,
    );
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final business = app.selectedBusiness;

    return ListView(
      padding: const EdgeInsets.fromLTRB(20, 24, 20, 32),
      children: [
        Row(
          children: [
            CircleAvatar(
              radius: 28,
              backgroundColor: LGColors.surfaceAlt,
              child: Text(
                _username?.isNotEmpty == true
                    ? _username!.characters.first.toUpperCase()
                    : 'A',
                style: LGText.inter(size: 23, weight: FontWeight.w700),
              ),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _username ?? 'Your account',
                    style: LGText.inter(size: 19, weight: FontWeight.w700),
                  ),
                  const SizedBox(height: 5),
                  Text(
                    'Account & preferences',
                    style: LGText.inter(size: 12, color: LGColors.textMuted),
                  ),
                ],
              ),
            ),
          ],
        ),
        const SizedBox(height: 30),
        const _SectionHeader('Account'),
        _SettingsGroup(
          icon: Icons.shield_outlined,
          title: 'Security',
          subtitle: 'Password and signed-in devices',
          children: [
            _SettingsCard(
              icon: Icons.lock_outline_rounded,
              title: 'Change Password',
              subtitle: 'Update your account password',
              onTap: () => showModalBottomSheet(
                context: context,
                isScrollControlled: true,
                backgroundColor: LGColors.surface,
                shape: const RoundedRectangleBorder(
                  borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
                ),
                builder: (_) => const _ChangePasswordSheet(),
              ),
            ),
            const SizedBox(height: 12),
            _SettingsCard(
              icon: Icons.verified_user_outlined,
              title: 'Two-Factor Authentication',
              subtitle: 'Add an extra sign-in step',
              onTap: () => showModalBottomSheet(
                context: context,
                isScrollControlled: true,
                useSafeArea: true,
                backgroundColor: LGColors.surface,
                shape: const RoundedRectangleBorder(
                  borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
                ),
                builder: (_) => const _TwoFactorSheet(),
              ),
            ),
            const SizedBox(height: 12),
            const _EmailVerificationCard(),
            const SizedBox(height: 12),
            _SessionsCard(future: _sessionsFuture, onChanged: _load),
          ],
        ),
        _SettingsGroup(
          icon: Icons.people_outline_rounded,
          title: 'Team',
          subtitle: 'Members, roles and invitations',
          children: [
            if (_tenantId != null)
              _TeamCard(
                tenantId: _tenantId!,
                future: _teamFuture,
                onChanged: _load,
              )
            else
              const Padding(padding: EdgeInsets.all(20), child: AppLoader()),
          ],
        ),
        _SettingsGroup(
          icon: Icons.credit_card_rounded,
          title: 'Billing',
          subtitle: 'Your plan and subscription',
          children: [_BillingCard(future: _billingFuture)],
        ),
        const SizedBox(height: 24),
        const _SectionHeader('Preferences'),
        _SettingsGroup(
          icon: Icons.notifications_none_rounded,
          title: 'Business alerts',
          subtitle: business?.name ?? 'Choose a business to manage alerts',
          children: [
            if (app.businesses.length > 1) BusinessPickerButton(app: app),
            if (business != null)
              _PushUrgencyCard(key: ValueKey(business.id), business: business)
            else
              const Padding(
                padding: EdgeInsets.all(16),
                child: Text(
                  'Add a business from Home to configure visitor alerts.',
                ),
              ),
          ],
        ),
        _SettingsGroup(
          icon: Icons.groups_2_rounded,
          title: 'AI team & business setup',
          subtitle: business?.name ?? 'Choose a business to set up its AI team',
          children: [
            if (business != null) ...[
              _SettingsCard(
                icon: Icons.support_agent_rounded,
                title: 'AI agents',
                subtitle: 'Who answers for ${business.name}, what each may do, and how they are doing',
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => AgentsScreen(businessId: business.id, businessName: business.name),
                  ),
                ),
              ),
              _SettingsCard(
                icon: Icons.storefront_rounded,
                title: 'Business setup',
                subtitle: 'Type of business, profile, opening hours and location',
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => BusinessSetupScreen(businessId: business.id, businessName: business.name),
                  ),
                ),
              ),
            ] else
              const Padding(
                padding: EdgeInsets.all(16),
                child: Text('Add a business from Home to set up its AI team.'),
              ),
          ],
        ),
        _SettingsGroup(
          icon: Icons.memory_rounded,
          title: 'AI providers',
          subtitle: business?.name ?? 'Choose a business to manage its AI',
          children: [
            if (business != null)
              _SettingsCard(
                icon: Icons.tune_rounded,
                title: 'AI services & usage',
                subtitle: 'Which services answer for ${business.name}, and what they cost',
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => AiSettingsScreen(businessId: business.id, businessName: business.name),
                  ),
                ),
              ),
            if (business != null)
              _SettingsCard(
                icon: Icons.auto_fix_high_rounded,
                title: 'AI actions & approvals',
                subtitle: 'What the receptionist may do for ${business.name}, and what waits for you',
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => AiActionsScreen(businessId: business.id, businessName: business.name),
                  ),
                ),
              )
            else
              const Padding(
                padding: EdgeInsets.all(16),
                child: Text('Add a business from Home to manage its AI providers.'),
              ),
          ],
        ),
        const SizedBox(height: 24),
        const _SectionHeader('Danger zone'),
        _SettingsGroup(
          icon: Icons.warning_amber_rounded,
          title: 'Delete account',
          subtitle: 'Permanently remove your account',
          children: [
            _SettingsCard(
              icon: Icons.delete_outline_rounded,
              title: 'Delete my account',
              subtitle: 'This cannot be undone',
              onTap: () => showModalBottomSheet(
                context: context,
                isScrollControlled: true,
                useSafeArea: true,
                backgroundColor: LGColors.surface,
                shape: const RoundedRectangleBorder(
                  borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
                ),
                builder: (_) => const _DeleteAccountSheet(),
              ),
            ),
          ],
        ),
        const SizedBox(height: 16),
        TextButton.icon(
          onPressed: _signOut,
          style: TextButton.styleFrom(
            foregroundColor: LGColors.danger,
            alignment: Alignment.centerLeft,
            padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 8),
          ),
          icon: const Icon(Icons.logout_rounded, size: 20),
          label: const Text('Sign Out'),
        ),
      ],
    );
  }
}

class _SettingsGroup extends StatelessWidget {
  const _SettingsGroup({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.children,
  });
  final IconData icon;
  final String title, subtitle;
  final List<Widget> children;
  @override
  Widget build(BuildContext context) => Container(
    margin: const EdgeInsets.only(bottom: 2),
    decoration: const BoxDecoration(
      border: Border(bottom: BorderSide(color: LGColors.border)),
    ),
    child: ExpansionTile(
      maintainState: true,
      tilePadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 6),
      childrenPadding: const EdgeInsets.only(top: 8, bottom: 20),
      shape: const Border(),
      collapsedShape: const Border(),
      leading: Icon(icon, color: LGColors.textMuted, size: 23),
      title: Text(
        title,
        style: LGText.inter(size: 15, weight: FontWeight.w600),
      ),
      subtitle: Text(
        subtitle,
        style: LGText.inter(size: 11, color: LGColors.textMuted),
      ),
      children: children,
    ),
  );
}

class _SectionHeader extends StatelessWidget {
  final String title;
  const _SectionHeader(this.title);

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8, left: 2),
      child: Text(
        title.toUpperCase(),
        style: LGText.inter(
          size: 11,
          weight: FontWeight.w700,
          color: LGColors.cyan,
        ).copyWith(letterSpacing: 1.5),
      ),
    );
  }
}

class _SettingsCard extends StatelessWidget {
  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;
  const _SettingsCard({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      elevation: 4,
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(
            children: [
              Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(
                  gradient: LGColors.accentGradient,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Icon(icon, color: Colors.white, size: 18),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: LGText.inter(size: 14, weight: FontWeight.w700),
                    ),
                    Text(
                      subtitle,
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                ),
              ),
              const Icon(
                Icons.chevron_right_rounded,
                color: LGColors.textMuted,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _SessionsCard extends StatelessWidget {
  final Future<List<UserSession>>? future;
  final VoidCallback onChanged;
  const _SessionsCard({required this.future, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      elevation: 4,
      borderRadius: BorderRadius.circular(14),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: FutureBuilder<List<UserSession>>(
          future: future,
          builder: (context, snapshot) {
            if (snapshot.connectionState != ConnectionState.done) {
              return const Padding(
                padding: EdgeInsets.symmetric(vertical: 8),
                child: SizedBox(
                  height: 18,
                  width: 18,
                  child: AppLoader(compact: true, color: LGColors.cyan),
                ),
              );
            }
            final sessions = snapshot.data ?? [];
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    const Icon(
                      Icons.devices_rounded,
                      color: LGColors.cyan,
                      size: 18,
                    ),
                    const SizedBox(width: 8),
                    Text(
                      'Active Sessions',
                      style: LGText.inter(size: 14, weight: FontWeight.w700),
                    ),
                    const Spacer(),
                    Text(
                      '${sessions.length}',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                ),
                if (sessions.isNotEmpty) ...[
                  const SizedBox(height: 10),
                  for (final s in sessions)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 6),
                      child: Row(
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  s.userAgent.isEmpty
                                      ? 'Unknown device'
                                      : s.userAgent,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: LGText.inter(size: 12),
                                ),
                                Text(
                                  s.ip.isEmpty ? 'Unknown IP' : s.ip,
                                  style: LGText.inter(
                                    size: 11,
                                    color: LGColors.textMuted,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          TextButton(
                            onPressed: () async {
                              await DashboardApi.instance.revokeSession(
                                s.sessionKey,
                              );
                              onChanged();
                            },
                            child: Text(
                              'Revoke',
                              style: LGText.inter(
                                size: 12,
                                color: LGColors.danger,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ],
            );
          },
        ),
      ),
    );
  }
}

class _PushUrgencyCard extends StatefulWidget {
  final Business business;
  const _PushUrgencyCard({super.key, required this.business});

  @override
  State<_PushUrgencyCard> createState() => _PushUrgencyCardState();
}

class _PushUrgencyCardState extends State<_PushUrgencyCard> {
  bool _saving = false;
  bool _failed = false;
  String? _message;
  String? _savedValue;

  Future<void> _update(String value) async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _message = null;
      _failed = false;
    });
    try {
      await DashboardApi.instance.updatePushMinUrgency(
        widget.business.id,
        value,
      );
      if (!mounted) return;
      setState(() {
        _savedValue = value;
        _message = 'Alert preference saved.';
      });
      await context.read<AppState>().refreshSelectedBusiness();
    } catch (e) {
      if (mounted) {
        setState(() {
          _failed = true;
          _message = e is ApiException
              ? e.message
              : 'Could not update preferences. Please try again.';
        });
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final business = widget.business;
    final selected = _savedValue ?? business.pushMinUrgency;
    const options = [
      (
        value: 'MEDIUM',
        title: 'Stay informed',
        detail: 'Medium, high and critical priority messages.',
        icon: Icons.notifications_outlined,
        color: LGColors.cyan,
      ),
      (
        value: 'HIGH',
        title: 'Important updates',
        detail: 'High and critical priority messages only.',
        icon: Icons.bolt_rounded,
        color: LGColors.purple,
      ),
      (
        value: 'CRITICAL',
        title: 'Critical only',
        detail: 'Only the most urgent visitor messages.',
        icon: Icons.priority_high_rounded,
        color: LGColors.warning,
      ),
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        LGPanel(
          child: Row(
            children: [
              const LGIconBadge(
                icon: Icons.notifications_active_outlined,
                size: 44,
              ),
              const SizedBox(width: 16),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const LGSectionLabel('ALERT PREFERENCES'),
                    const SizedBox(height: 7),
                    Text(
                      business.name,
                      style: LGText.inter(size: 17, weight: FontWeight.w700),
                    ),
                    const SizedBox(height: 5),
                    Text(
                      'Applies to this business only',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 24),
        Text(
          'When should we notify you?',
          style: LGText.inter(size: 18, weight: FontWeight.w700),
        ),
        const SizedBox(height: 8),
        Text(
          'Choose the minimum message priority for alerts. Your choice saves automatically.',
          style: LGText.inter(size: 13, color: LGColors.textMuted, height: 1.5),
        ),
        const SizedBox(height: 18),
        for (final option in options)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: Semantics(
              selected: selected == option.value,
              button: true,
              child: Material(
                color: selected == option.value
                    ? option.color.withValues(alpha: .10)
                    : LGColors.surface,
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(18),
                  side: BorderSide(
                    color: selected == option.value
                        ? option.color
                        : LGColors.border,
                  ),
                ),
                clipBehavior: Clip.antiAlias,
                child: InkWell(
                  onTap: _saving || selected == option.value
                      ? null
                      : () => _update(option.value),
                  child: Padding(
                    padding: const EdgeInsets.all(18),
                    child: Row(
                      children: [
                        Icon(option.icon, color: option.color, size: 24),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                option.title,
                                style: LGText.inter(
                                  size: 14,
                                  weight: FontWeight.w700,
                                ),
                              ),
                              const SizedBox(height: 5),
                              Text(
                                option.detail,
                                style: LGText.inter(
                                  size: 12,
                                  color: LGColors.textMuted,
                                  height: 1.5,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(width: 12),
                        Icon(
                          selected == option.value
                              ? Icons.radio_button_checked
                              : Icons.radio_button_off,
                          size: 20,
                          color: selected == option.value
                              ? option.color
                              : LGColors.textMuted,
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ),
        if (_saving)
          const Padding(
            padding: EdgeInsets.only(top: 8),
            child: AppLoader(compact: true),
          ),
        if (_message != null)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: Semantics(
              liveRegion: true,
              child: Text(
                _message!,
                style: LGText.inter(
                  size: 13,
                  color: _failed ? LGColors.danger : LGColors.green,
                ),
              ),
            ),
          ),
      ],
    );
  }
}

class _TeamCard extends StatelessWidget {
  final int tenantId;
  final Future<List<TeamMember>>? future;
  final VoidCallback onChanged;
  const _TeamCard({
    required this.tenantId,
    required this.future,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      elevation: 4,
      borderRadius: BorderRadius.circular(14),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: FutureBuilder<List<TeamMember>>(
          future: future,
          builder: (context, snapshot) {
            final members = snapshot.data ?? [];
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final m in members)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                m.username,
                                style: LGText.inter(
                                  size: 13,
                                  weight: FontWeight.w700,
                                ),
                              ),
                              Text(
                                m.email,
                                style: LGText.inter(
                                  size: 12,
                                  color: LGColors.textMuted,
                                ),
                              ),
                            ],
                          ),
                        ),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 8,
                            vertical: 2,
                          ),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.06),
                            borderRadius: BorderRadius.circular(999),
                          ),
                          child: Text(
                            m.role,
                            style: LGText.inter(
                              size: 10,
                              color: LGColors.textMuted,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                if (members.isNotEmpty) const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: TextButton.icon(
                        onPressed: () =>
                            _showInviteDialog(context, tenantId, onChanged),
                        icon: const Icon(
                          Icons.person_add_rounded,
                          size: 18,
                          color: LGColors.cyan,
                        ),
                        label: Text(
                          'Invite teammate',
                          style: LGText.inter(size: 13, color: LGColors.cyan),
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            );
          },
        ),
      ),
    );
  }
}

void _showInviteDialog(
  BuildContext context,
  int tenantId,
  VoidCallback onChanged,
) {
  final emailCtrl = TextEditingController();
  showDialog(
    context: context,
    builder: (dialogContext) => AlertDialog(
      backgroundColor: LGColors.surface,
      title: Text('Invite teammate', style: LGText.orbitron(size: 16)),
      content: TextField(
        controller: emailCtrl,
        keyboardType: TextInputType.emailAddress,
        decoration: const InputDecoration(hintText: 'teammate@example.com'),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(dialogContext).pop(),
          child: Text(
            'Cancel',
            style: LGText.inter(size: 13, color: LGColors.textMuted),
          ),
        ),
        TextButton(
          onPressed: () async {
            if (emailCtrl.text.trim().isEmpty) return;
            try {
              final link = await DashboardApi.instance.inviteTeammate(
                tenantId,
                emailCtrl.text.trim(),
              );
              onChanged();
              if (!dialogContext.mounted) return;
              Navigator.of(dialogContext).pop();
              if (!context.mounted) return;
              showDialog(
                context: context,
                builder: (linkContext) => AlertDialog(
                  title: const Text('Share invitation'),
                  content: SelectableText(
                    'Send this link to your teammate. No email has been sent.\n\n$link',
                  ),
                  actions: [
                    TextButton(
                      onPressed: () => Navigator.of(linkContext).pop(),
                      child: const Text('Done'),
                    ),
                  ],
                ),
              );
            } catch (error) {
              if (dialogContext.mounted) {
                ScaffoldMessenger.of(
                  dialogContext,
                ).showSnackBar(SnackBar(content: Text(error.toString())));
              }
            }
          },
          child: Text(
            'Create invite link',
            style: LGText.inter(size: 13, color: LGColors.cyan),
          ),
        ),
      ],
    ),
  );
}

class _BillingCard extends StatelessWidget {
  final Future<BillingStatus>? future;
  const _BillingCard({required this.future});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: LGColors.surfaceAlt,
      elevation: 4,
      borderRadius: BorderRadius.circular(14),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: FutureBuilder<BillingStatus>(
          future: future,
          builder: (context, snapshot) {
            if (snapshot.connectionState != ConnectionState.done) {
              return const Padding(
                padding: EdgeInsets.symmetric(vertical: 8),
                child: SizedBox(
                  height: 18,
                  width: 18,
                  child: AppLoader(compact: true, color: LGColors.cyan),
                ),
              );
            }
            final billing = snapshot.data;
            if (billing == null) {
              return Text(
                'Could not load billing status.',
                style: LGText.inter(size: 13, color: LGColors.textMuted),
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    const Icon(
                      Icons.workspace_premium_rounded,
                      color: LGColors.cyan,
                      size: 18,
                    ),
                    const SizedBox(width: 8),
                    Text(
                      billing.planDisplay,
                      style: LGText.inter(size: 14, weight: FontWeight.w700),
                    ),
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  billing.isTrial
                      ? '${billing.trialDaysLeft} day${billing.trialDaysLeft == 1 ? '' : 's'} left on your free trial.'
                      : billing.isActiveSubscription
                      ? 'Your subscription is active.'
                      : 'Pick a plan to launch your AI receptionist.',
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
                const SizedBox(height: 12),
                for (final plan in billing.plans)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Row(
                      children: [
                        Expanded(
                          child: Text(
                            '${plan.label} — ${plan.price}',
                            style: LGText.inter(size: 13),
                          ),
                        ),
                        if (billing.plan == plan.id &&
                            billing.isActiveSubscription)
                          Text(
                            'CURRENT',
                            style: LGText.inter(
                              size: 11,
                              weight: FontWeight.w700,
                              color: LGColors.green,
                            ),
                          )
                        else
                          SizedBox(
                            height: 30,
                            child: GradientButton(
                              label: 'SUBSCRIBE',
                              height: 30,
                              onPressed: () => showModalBottomSheet(
                                context: context,
                                isScrollControlled: true,
                                useSafeArea: true,
                                backgroundColor: LGColors.surface,
                                shape: const RoundedRectangleBorder(
                                  borderRadius: BorderRadius.vertical(
                                    top: Radius.circular(20),
                                  ),
                                ),
                                builder: (_) => _CheckoutSheet(
                                  plan: plan,
                                  initialLocationCount: billing.locationCount,
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                if (billing.isActiveSubscription) ...[
                  const SizedBox(height: 4),
                  if (billing.cancelAtPeriodEnd)
                    _BillingActionRow(
                      label: billing.currentPeriodEnd != null
                          ? 'Cancels on ${_formatDate(billing.currentPeriodEnd!)}'
                          : 'Scheduled to cancel',
                      actionLabel: 'Resume subscription',
                      color: LGColors.green,
                      onPressed: () async {
                        try {
                          await DashboardApi.instance.resumeSubscription();
                          if (context.mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                content: Text('Your subscription will continue.'),
                              ),
                            );
                          }
                        } on ApiException catch (e) {
                          if (context.mounted) {
                            ScaffoldMessenger.of(
                              context,
                            ).showSnackBar(SnackBar(content: Text(e.message)));
                          }
                        }
                      },
                    )
                  else
                    _BillingActionRow(
                      label: billing.currentPeriodEnd != null
                          ? 'Renews ${_formatDate(billing.currentPeriodEnd!)}'
                          : 'Active subscription',
                      actionLabel: 'Cancel subscription',
                      color: LGColors.danger,
                      onPressed: () => _confirmCancel(context),
                    ),
                ],
              ],
            );
          },
        ),
      ),
    );
  }

  void _confirmCancel(BuildContext context) {
    showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        backgroundColor: LGColors.surface,
        title: const Text('Cancel subscription?'),
        content: const Text(
          "You'll keep access until the end of your current billing period, "
          "then your plan won't renew.",
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Keep subscription'),
          ),
          TextButton(
            onPressed: () async {
              Navigator.pop(dialogContext);
              try {
                await DashboardApi.instance.cancelSubscription();
                if (context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(
                      content: Text(
                        "Your subscription will end at the period's close.",
                      ),
                    ),
                  );
                }
              } on ApiException catch (e) {
                if (context.mounted) {
                  ScaffoldMessenger.of(
                    context,
                  ).showSnackBar(SnackBar(content: Text(e.message)));
                }
              }
            },
            child: Text(
              'Cancel subscription',
              style: TextStyle(color: LGColors.danger),
            ),
          ),
        ],
      ),
    );
  }
}

String _formatDate(DateTime d) {
  const months = [
    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
  ];
  return '${months[d.month - 1]} ${d.day}, ${d.year}';
}

class _BillingActionRow extends StatelessWidget {
  final String label;
  final String actionLabel;
  final Color color;
  final VoidCallback onPressed;
  const _BillingActionRow({
    required this.label,
    required this.actionLabel,
    required this.color,
    required this.onPressed,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 4),
      child: Row(
        children: [
          Expanded(
            child: Text(
              label,
              style: LGText.inter(size: 12, color: LGColors.textMuted),
            ),
          ),
          TextButton(
            onPressed: onPressed,
            child: Text(
              actionLabel,
              style: LGText.inter(size: 12, weight: FontWeight.w700, color: color),
            ),
          ),
        ],
      ),
    );
  }
}

/// Mirrors receptionist.html's checkout modal: a location-count stepper
/// with a live re-quoted price (the backend, never the client, decides
/// what gets charged), a feature summary for that tier, and a ToS
/// checkbox that must be ticked before Subscribe is enabled.
class _CheckoutSheet extends StatefulWidget {
  final BillingPlan plan;
  final int initialLocationCount;
  const _CheckoutSheet({required this.plan, required this.initialLocationCount});

  @override
  State<_CheckoutSheet> createState() => _CheckoutSheetState();
}

class _CheckoutSheetState extends State<_CheckoutSheet> {
  late int _locationCount = widget.initialLocationCount.clamp(1, 999);
  Future<BillingQuote>? _quoteFuture;
  bool _agreed = false;
  bool _starting = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadQuote();
  }

  void _loadQuote() {
    _quoteFuture = DashboardApi.instance.billingQuote(_locationCount);
  }

  void _changeCount(int delta) {
    setState(() {
      _locationCount = (_locationCount + delta).clamp(1, 999);
      _loadQuote();
    });
  }

  Future<void> _subscribe() async {
    if (!_agreed) return;
    setState(() {
      _starting = true;
      _error = null;
    });
    try {
      final url = await DashboardApi.instance.createCheckout(
        widget.plan.id,
        locationCount: _locationCount,
        termsAccepted: true,
      );
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } catch (_) {
      setState(() => _error = 'Could not start checkout.');
    } finally {
      if (mounted) setState(() => _starting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        left: 24,
        right: 24,
        top: 24,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(widget.plan.label, style: LGText.orbitron(size: 18)),
          const SizedBox(height: 16),
          Row(
            children: [
              Text(
                'Locations',
                style: LGText.inter(size: 13, weight: FontWeight.w600),
              ),
              const Spacer(),
              IconButton(
                onPressed: () => _changeCount(-1),
                icon: const Icon(Icons.remove_circle_outline_rounded),
              ),
              Text('$_locationCount', style: LGText.orbitron(size: 16)),
              IconButton(
                onPressed: () => _changeCount(1),
                icon: const Icon(Icons.add_circle_outline_rounded),
              ),
            ],
          ),
          const SizedBox(height: 8),
          FutureBuilder<BillingQuote>(
            future: _quoteFuture,
            builder: (context, snapshot) {
              if (snapshot.connectionState != ConnectionState.done) {
                return const Padding(
                  padding: EdgeInsets.symmetric(vertical: 16),
                  child: Center(
                    child: AppLoader(compact: true, color: LGColors.cyan),
                  ),
                );
              }
              final quote = snapshot.data;
              if (quote == null || quote.contactSalesRequired) {
                return Text(
                  'That many locations needs a custom plan - contact sales.',
                  style: LGText.inter(size: 13, color: LGColors.textMuted),
                );
              }
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${quote.priceDisplay}/month',
                    style: LGText.orbitron(size: 24, color: LGColors.cyan),
                  ),
                  Text(
                    'Billed monthly, renews automatically until cancelled.',
                    style: LGText.inter(size: 11.5, color: LGColors.textMuted),
                  ),
                  if (quote.aiConversationsMax != null) ...[
                    const SizedBox(height: 10),
                    Text(
                      'Up to ${quote.aiConversationsMax} AI conversations/month · '
                      '${quote.teamSeatsMax ?? '—'} team seats',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                ],
              );
            },
          ),
          const SizedBox(height: 18),
          InkWell(
            onTap: () => setState(() => _agreed = !_agreed),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Checkbox(
                  value: _agreed,
                  onChanged: (v) => setState(() => _agreed = v ?? false),
                ),
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: Text(
                      'I agree to the Terms of Service and acknowledge the '
                      'Privacy Policy.',
                      style: LGText.inter(size: 12.5),
                    ),
                  ),
                ),
              ],
            ),
          ),
          if (_error != null) ...[
            const SizedBox(height: 8),
            Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
          ],
          const SizedBox(height: 10),
          GradientButton(
            label: 'SUBSCRIBE',
            loading: _starting,
            onPressed: _agreed ? _subscribe : null,
          ),
        ],
      ),
    );
  }
}

class _ChangePasswordSheet extends StatefulWidget {
  const _ChangePasswordSheet();

  @override
  State<_ChangePasswordSheet> createState() => _ChangePasswordSheetState();
}

class _ChangePasswordSheetState extends State<_ChangePasswordSheet> {
  final _oldCtrl = TextEditingController();
  final _newCtrl = TextEditingController();
  bool _saving = false;
  String? _message;

  @override
  void dispose() {
    _oldCtrl.dispose();
    _newCtrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_oldCtrl.text.isEmpty || _newCtrl.text.length < 8) {
      setState(
        () => _message =
            'Enter your current password and a new one (min 8 characters).',
      );
      return;
    }
    setState(() {
      _saving = true;
      _message = null;
    });
    try {
      await DashboardApi.instance.changePassword(_oldCtrl.text, _newCtrl.text);
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (e) {
      setState(() => _message = e.message);
    } catch (_) {
      setState(() => _message = 'Could not change password.');
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        left: 24,
        right: 24,
        top: 24,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Change Password', style: LGText.orbitron(size: 18)),
          const SizedBox(height: 16),
          TextField(
            controller: _oldCtrl,
            obscureText: true,
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.lock_outline_rounded),
              hintText: 'Current password',
            ),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _newCtrl,
            obscureText: true,
            decoration: const InputDecoration(
              prefixIcon: Icon(Icons.lock_rounded),
              hintText: 'New password (min 8 characters)',
            ),
          ),
          if (_message != null) ...[
            const SizedBox(height: 10),
            Text(
              _message!,
              style: LGText.inter(size: 12, color: LGColors.danger),
            ),
          ],
          const SizedBox(height: 20),
          GradientButton(
            label: 'UPDATE PASSWORD',
            loading: _saving,
            onPressed: _save,
          ),
        ],
      ),
    );
  }
}

class _TwoFactorSheet extends StatefulWidget {
  const _TwoFactorSheet();

  @override
  State<_TwoFactorSheet> createState() => _TwoFactorSheetState();
}

class _TwoFactorSheetState extends State<_TwoFactorSheet> {
  Future<bool>? _statusFuture;
  String? _secret;
  final _codeCtrl = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _statusFuture = DashboardApi.instance.twoFactorStatus();
  }

  @override
  void dispose() {
    _codeCtrl.dispose();
    super.dispose();
  }

  Future<void> _startSetup() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final (secret, _) = await DashboardApi.instance.setupTwoFactor();
      setState(() => _secret = secret);
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _verify() async {
    if (_codeCtrl.text.trim().length != 6) {
      setState(() => _error = 'Enter the 6-digit code from your authenticator app.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await DashboardApi.instance.verifyTwoFactor(_codeCtrl.text.trim());
      if (mounted) {
        setState(() {
          _statusFuture = Future.value(true);
          _secret = null;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Two-factor authentication is on.')),
        );
      }
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _disable() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await DashboardApi.instance.disableTwoFactor();
      if (mounted) setState(() => _statusFuture = Future.value(false));
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        left: 24,
        right: 24,
        top: 24,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: FutureBuilder<bool>(
        future: _statusFuture,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const SizedBox(
              height: 120,
              child: Center(child: AppLoader(color: LGColors.cyan)),
            );
          }
          final enabled = snapshot.data ?? false;
          return Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Two-Factor Authentication', style: LGText.orbitron(size: 17)),
              const SizedBox(height: 8),
              if (enabled) ...[
                Text(
                  "Two-factor authentication is on. You'll need a code from "
                  'your authenticator app to sign in.',
                  style: LGText.inter(size: 13, color: LGColors.textMuted),
                ),
                if (_error != null) ...[
                  const SizedBox(height: 10),
                  Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
                ],
                const SizedBox(height: 18),
                SizedBox(
                  width: double.infinity,
                  child: OutlinedButton(
                    onPressed: _busy ? null : _disable,
                    child: _busy
                        ? const SizedBox(
                            height: 16,
                            width: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Text('Disable two-factor authentication'),
                  ),
                ),
              ] else if (_secret == null) ...[
                Text(
                  "Add an extra step when signing in - we'll ask for a code "
                  'from an authenticator app like Google Authenticator or Authy.',
                  style: LGText.inter(size: 13, color: LGColors.textMuted),
                ),
                if (_error != null) ...[
                  const SizedBox(height: 10),
                  Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
                ],
                const SizedBox(height: 18),
                GradientButton(
                  label: 'SET UP TWO-FACTOR AUTH',
                  loading: _busy,
                  onPressed: _startSetup,
                ),
              ] else ...[
                Text(
                  'Add this key to your authenticator app, then enter the '
                  '6-digit code it shows.',
                  style: LGText.inter(size: 13, color: LGColors.textMuted),
                ),
                const SizedBox(height: 12),
                SelectableText(
                  _secret!,
                  style: LGText.inter(size: 15, weight: FontWeight.w700).copyWith(
                    letterSpacing: 2,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
                const SizedBox(height: 16),
                TextField(
                  controller: _codeCtrl,
                  keyboardType: TextInputType.number,
                  maxLength: 6,
                  decoration: const InputDecoration(
                    prefixIcon: Icon(Icons.pin_rounded),
                    hintText: '6-digit code',
                    counterText: '',
                  ),
                ),
                if (_error != null) ...[
                  const SizedBox(height: 4),
                  Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
                ],
                const SizedBox(height: 10),
                GradientButton(
                  label: 'VERIFY & ENABLE',
                  loading: _busy,
                  onPressed: _verify,
                ),
              ],
            ],
          );
        },
      ),
    );
  }
}

class _EmailVerificationCard extends StatefulWidget {
  const _EmailVerificationCard();

  @override
  State<_EmailVerificationCard> createState() => _EmailVerificationCardState();
}

class _EmailVerificationCardState extends State<_EmailVerificationCard> {
  Future<(String, bool)>? _future;
  bool _sending = false;
  String? _message;

  @override
  void initState() {
    super.initState();
    _future = DashboardApi.instance.emailVerificationStatus();
  }

  Future<void> _resend() async {
    setState(() {
      _sending = true;
      _message = null;
    });
    try {
      await DashboardApi.instance.resendVerificationEmail();
      setState(() => _message = 'Verification email sent.');
    } on ApiException catch (e) {
      setState(() => _message = e.message);
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<(String, bool)>(
      future: _future,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const SizedBox.shrink();
        }
        final data = snapshot.data;
        if (data == null || data.$2) return const SizedBox.shrink();
        return Material(
          color: LGColors.surfaceAlt,
          elevation: 4,
          borderRadius: BorderRadius.circular(14),
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Row(
              children: [
                const Icon(Icons.mark_email_unread_outlined, color: LGColors.warning),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Verify your email',
                        style: LGText.inter(size: 13, weight: FontWeight.w700),
                      ),
                      Text(
                        _message ?? data.$1,
                        style: LGText.inter(size: 11, color: LGColors.textMuted),
                      ),
                    ],
                  ),
                ),
                TextButton(
                  onPressed: _sending ? null : _resend,
                  child: _sending
                      ? const SizedBox(
                          height: 14,
                          width: 14,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('Resend'),
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _DeleteAccountSheet extends StatefulWidget {
  const _DeleteAccountSheet();

  @override
  State<_DeleteAccountSheet> createState() => _DeleteAccountSheetState();
}

class _DeleteAccountSheetState extends State<_DeleteAccountSheet> {
  bool _requested = false;
  bool _busy = false;
  String? _error;

  Future<void> _request() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await DashboardApi.instance.requestAccountDeletion();
      setState(() => _requested = true);
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _confirm() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await DashboardApi.instance.confirmAccountDeletion();
      await Session.instance.clearToken();
      if (mounted) {
        Navigator.of(context).pushAndRemoveUntil(
          MaterialPageRoute(builder: (_) => const SplashScreen()),
          (route) => false,
        );
      }
    } on ApiException catch (e) {
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.only(
        left: 24,
        right: 24,
        top: 24,
        bottom: MediaQuery.of(context).viewInsets.bottom + 24,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Delete your account?',
            style: LGText.orbitron(size: 17, color: LGColors.danger),
          ),
          const SizedBox(height: 10),
          Text(
            _requested
                ? "This is permanent. Confirming removes your account and "
                      "everything in it that only you can see. If you still "
                      "own a business, ownership is handed to another active "
                      "teammate, or deleted if there isn't one."
                : "We'll email you to confirm before anything is deleted - "
                      "this first step doesn't delete anything yet.",
            style: LGText.inter(size: 13, color: LGColors.textMuted, height: 1.5),
          ),
          if (_error != null) ...[
            const SizedBox(height: 10),
            Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
          ],
          const SizedBox(height: 20),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton(
              style: ElevatedButton.styleFrom(
                backgroundColor: LGColors.danger,
                foregroundColor: Colors.white,
              ),
              onPressed: _busy ? null : (_requested ? _confirm : _request),
              child: _busy
                  ? const SizedBox(
                      height: 18,
                      width: 18,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Colors.white,
                      ),
                    )
                  : Text(_requested ? 'Permanently delete my account' : 'Request account deletion'),
            ),
          ),
        ],
      ),
    );
  }
}
