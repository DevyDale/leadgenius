// The guide's structured answers drawn as cards (the same card types as the
// web dashboard's Dale panel; backend receptionist/guide/intents.py):
// progress, recommendations, diagnosis, walkthrough, feature, compare,
// navigate and action. Every button does something real: navigation goes
// through GuideRouter/GuideSpotlight, actions call the app's existing
// permission-checked endpoint and then ask the server to verify the result.
import 'package:flutter/material.dart';

import '../services/guide.dart';
import '../theme.dart';

/// What a card's buttons need from the Dale panel.
class GuideCardHost {
  const GuideCardHost({
    required this.businessId,
    required this.close,
    required this.say,
    required this.ask,
    this.dismiss,
  });
  final int? businessId;

  /// Closes the Dale panel before navigating, so the user sees the screen.
  final VoidCallback close;
  final void Function(String text, {List<GuideJson> cards}) say;

  /// Sends a question to Dale (e.g. "Explain this" on a compact card).
  final void Function(String text) ask;
  final void Function(String id)? dismiss;

  Future<void> showMe(GuideJson target) async {
    close();
    await GuideSpotlight.instance.showMe(target);
  }

  Future<void> startTour(String id) async {
    close();
    await GuideSpotlight.instance.startTour(id);
  }

  Future<void> run(BuildContext context, GuideJson action) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('${action['label']}'),
        content: Text('${action['confirm'] ?? 'Are you sure?'}'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Yes, do it'),
          ),
        ],
      ),
    );
    if (ok != true) return;
    final result = await GuideApi.runAction(action, businessId);
    say(result.message);
  }
}

class GuideCard extends StatelessWidget {
  const GuideCard(this.card, {super.key, required this.host});
  final GuideJson card;
  final GuideCardHost host;

  @override
  Widget build(BuildContext context) {
    switch (card['type']) {
      case 'progress':
        return GuideProgressCard(card, host: host);
      case 'recommendations':
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final item in (card['items'] as List? ?? const []))
              GuideRecommendation(
                Map<String, dynamic>.from(item as Map),
                host: host,
              ),
          ],
        );
      case 'diagnosis':
        return _Diagnosis(card, host: host);
      case 'walkthrough':
        return _Walkthrough(card, host: host);
      case 'feature':
        return GuideFeatureCard(card, host: host);
      case 'compare':
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (final item in (card['items'] as List? ?? const []))
              GuideFeatureCard(
                Map<String, dynamic>.from(item as Map),
                host: host,
                compact: true,
              ),
          ],
        );
      case 'navigate':
        return Align(
          alignment: Alignment.centerLeft,
          child: _Chip(
            icon: Icons.near_me_rounded,
            label: '${card['label'] ?? 'Show me'}',
            onTap: () => host.showMe(card),
          ),
        );
      case 'action':
        return Align(
          alignment: Alignment.centerLeft,
          child: _Chip(
            icon: Icons.bolt_rounded,
            label: '${card['label']}',
            onTap: () => host.run(context, card),
          ),
        );
    }
    return const SizedBox.shrink();
  }
}

class _Box extends StatelessWidget {
  const _Box({required this.child, this.accent, this.keyName});
  final Widget child;
  final Color? accent;
  final String? keyName;

  @override
  Widget build(BuildContext context) => Container(
    key: keyName == null ? null : ValueKey(keyName),
    margin: const EdgeInsets.only(top: 8),
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: LGColors.surfaceAlt,
      borderRadius: BorderRadius.circular(14),
      border: Border.all(
        color: (accent ?? LGColors.border).withValues(
          alpha: accent == null ? 1 : .45,
        ),
      ),
    ),
    child: child,
  );
}

class _Chip extends StatelessWidget {
  const _Chip({required this.icon, required this.label, required this.onTap});
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 6, right: 6),
    child: ActionChip(
      avatar: Icon(icon, size: 16, color: LGColors.cyan),
      label: Text(
        label,
        style: LGText.inter(size: 12.5, weight: FontWeight.w600),
      ),
      onPressed: onTap,
      backgroundColor: LGColors.cyan.withValues(alpha: .1),
      side: BorderSide(color: LGColors.cyan.withValues(alpha: .35)),
      shape: const StadiumBorder(),
      visualDensity: VisualDensity.compact,
    ),
  );
}

Widget _title(String text, {double size = 14}) => Text(
  text,
  style: LGText.inter(size: size, weight: FontWeight.w700),
);
Widget _muted(String text, {double size = 12.5}) => Text(
  text,
  style: LGText.inter(size: size, height: 1.4, color: LGColors.textMuted),
);

/// The setup checklist, read from the business's real state.
class GuideProgressCard extends StatelessWidget {
  const GuideProgressCard(this.card, {super.key, required this.host});
  final GuideJson card;
  final GuideCardHost host;

  @override
  Widget build(BuildContext context) {
    final done = (card['done'] as num?)?.toInt() ?? 0;
    final total = (card['total'] as num?)?.toInt() ?? 0;
    final steps = [
      for (final s in (card['steps'] as List? ?? const []))
        Map<String, dynamic>.from(s as Map),
    ];
    final complete = card['complete'] == true;
    return _Box(
      keyName: 'guide-progress',
      accent: LGColors.cyan,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: _title(complete ? 'Setup complete' : 'Your setup'),
              ),
              Text(
                '$done of $total',
                style: LGText.inter(
                  size: 12,
                  weight: FontWeight.w700,
                  color: LGColors.cyan,
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          ClipRRect(
            borderRadius: BorderRadius.circular(6),
            child: LinearProgressIndicator(
              value: total == 0 ? 0 : done / total,
              minHeight: 6,
              backgroundColor: Colors.white10,
              color: LGColors.cyan,
            ),
          ),
          const SizedBox(height: 6),
          for (final s in steps)
            InkWell(
              borderRadius: BorderRadius.circular(8),
              onTap: s['done'] == true
                  ? null
                  : () => host.showMe({
                      'type': 'navigate',
                      'feature': s['feature'],
                      'page': s['page'] ?? '',
                      'section': s['section'] ?? '',
                      'anchor': s['anchor'] ?? '',
                      'title': s['label'],
                      'what': s['detail'],
                    }),
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 5),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(
                      s['done'] == true
                          ? Icons.check_circle_rounded
                          : Icons.radio_button_unchecked_rounded,
                      size: 18,
                      color: s['done'] == true
                          ? LGColors.green
                          : LGColors.textMuted,
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '${s['label']}',
                            style: LGText.inter(
                              size: 13,
                              weight: FontWeight.w600,
                              color: s['done'] == true
                                  ? LGColors.textMuted
                                  : LGColors.textPrimary,
                            ),
                          ),
                          if (s['done'] != true &&
                              '${s['detail'] ?? ''}'.isNotEmpty)
                            _muted('${s['detail']}', size: 11.5),
                          if (s['done'] != true && s['can_do'] == false)
                            _muted(
                              'An owner or admin needs to do this.',
                              size: 11.5,
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// One suggestion, with why it is shown and a dismiss button.
class GuideRecommendation extends StatelessWidget {
  const GuideRecommendation(this.item, {super.key, required this.host});
  final GuideJson item;
  final GuideCardHost host;

  @override
  Widget build(BuildContext context) {
    final action = item['action'] is Map
        ? Map<String, dynamic>.from(item['action'] as Map)
        : null;
    return _Box(
      keyName: 'guide-rec-${item['id']}',
      accent: item['kind'] == 'attention' ? LGColors.warning : LGColors.purple,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: _title('${item['title']}', size: 13.5)),
              if (host.dismiss != null)
                InkWell(
                  onTap: () => host.dismiss!('${item['id']}'),
                  child: Semantics(
                    label: 'Hide this suggestion',
                    button: true,
                    child: const Padding(
                      padding: EdgeInsets.all(2),
                      child: Icon(
                        Icons.close_rounded,
                        size: 16,
                        color: LGColors.textMuted,
                      ),
                    ),
                  ),
                ),
            ],
          ),
          if ('${item['detail'] ?? ''}'.isNotEmpty) ...[
            const SizedBox(height: 3),
            _muted('${item['detail']}'),
          ],
          if ('${item['why'] ?? ''}'.isNotEmpty) ...[
            const SizedBox(height: 3),
            Text(
              '${item['why']}',
              style: LGText.inter(
                size: 11,
                color: LGColors.textMuted.withValues(alpha: .8),
              ),
            ),
          ],
          if (action != null)
            Align(
              alignment: Alignment.centerLeft,
              child: _Chip(
                icon: action['type'] == 'walkthrough'
                    ? Icons.route_rounded
                    : Icons.near_me_rounded,
                label: '${action['label']}',
                onTap: () => action['type'] == 'walkthrough'
                    ? host.startTour('${action['id']}')
                    : host.showMe(action),
              ),
            ),
        ],
      ),
    );
  }
}

class _Diagnosis extends StatelessWidget {
  const _Diagnosis(this.card, {required this.host});
  final GuideJson card;
  final GuideCardHost host;

  static const _colors = {
    'ok': LGColors.green,
    'warn': LGColors.warning,
    'fail': LGColors.danger,
  };
  static const _icons = {
    'ok': Icons.check_circle_rounded,
    'warn': Icons.error_outline_rounded,
    'fail': Icons.cancel_rounded,
  };

  @override
  Widget build(BuildContext context) {
    final checks = [
      for (final c in (card['checks'] as List? ?? const []))
        Map<String, dynamic>.from(c as Map),
    ];
    return _Box(
      keyName: 'guide-diagnosis',
      accent: _colors[card['verdict']] ?? LGColors.border,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _title('Health check'),
          for (final c in checks)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    _icons[c['status']] ?? Icons.help_outline_rounded,
                    size: 18,
                    color: _colors[c['status']] ?? LGColors.textMuted,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${c['label']}',
                          style: LGText.inter(
                            size: 13,
                            weight: FontWeight.w600,
                          ),
                        ),
                        _muted('${c['detail']}', size: 12),
                        Wrap(
                          children: [
                            if (c['action'] is Map)
                              _Chip(
                                icon: Icons.bolt_rounded,
                                label: '${(c['action'] as Map)['label']}',
                                onTap: () => host.run(
                                  context,
                                  Map<String, dynamic>.from(c['action'] as Map),
                                ),
                              ),
                            if (c['fix'] is Map)
                              _Chip(
                                icon: Icons.near_me_rounded,
                                label: '${(c['fix'] as Map)['label']}',
                                onTap: () => host.showMe(
                                  Map<String, dynamic>.from(c['fix'] as Map),
                                ),
                              ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

class _Walkthrough extends StatelessWidget {
  const _Walkthrough(this.card, {required this.host});
  final GuideJson card;
  final GuideCardHost host;

  @override
  Widget build(BuildContext context) {
    final steps = [
      for (final s in (card['steps'] as List? ?? const []))
        Map<String, dynamic>.from(s as Map),
    ];
    return _Box(
      keyName: 'guide-walkthrough',
      accent: LGColors.purple,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _title('${card['title']}'),
          if ('${card['summary'] ?? ''}'.isNotEmpty) ...[
            const SizedBox(height: 3),
            _muted('${card['summary']}'),
          ],
          const SizedBox(height: 6),
          for (var i = 0; i < steps.length; i++)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(
                children: [
                  Container(
                    width: 20,
                    height: 20,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: steps[i]['done'] == true
                          ? LGColors.green.withValues(alpha: .2)
                          : Colors.white10,
                    ),
                    child: steps[i]['done'] == true
                        ? const Icon(
                            Icons.check_rounded,
                            size: 13,
                            color: LGColors.green,
                          )
                        : Text(
                            '${i + 1}',
                            style: LGText.inter(
                              size: 10.5,
                              weight: FontWeight.w700,
                            ),
                          ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      '${steps[i]['title']}',
                      style: LGText.inter(size: 12.5),
                    ),
                  ),
                ],
              ),
            ),
          if (card['startable'] != false)
            Align(
              alignment: Alignment.centerLeft,
              child: _Chip(
                icon: Icons.play_arrow_rounded,
                label: 'Start walkthrough',
                onTap: () => host.startTour('${card['id']}'),
              ),
            ),
        ],
      ),
    );
  }
}

/// What a feature is, why it matters and how to use it.
class GuideFeatureCard extends StatelessWidget {
  const GuideFeatureCard(
    this.card, {
    super.key,
    required this.host,
    this.compact = false,
  });
  final GuideJson card;
  final GuideCardHost host;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final how = [for (final h in (card['how'] as List? ?? const [])) '$h'];
    final notes = [for (final n in (card['notes'] as List? ?? const [])) '$n'];
    final show = card['show'] is Map
        ? Map<String, dynamic>.from(card['show'] as Map)
        : null;
    final walk = card['walkthrough'] is Map
        ? Map<String, dynamic>.from(card['walkthrough'] as Map)
        : null;
    return _Box(
      keyName: 'guide-feature-${card['id']}',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _title('${card['title']}'),
          const SizedBox(height: 4),
          _muted('${card['what']}'),
          if (!compact && '${card['why'] ?? ''}'.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(
              'Why it matters',
              style: LGText.inter(
                size: 11,
                weight: FontWeight.w800,
                color: LGColors.cyan,
              ),
            ),
            _muted('${card['why']}'),
          ],
          if (!compact && how.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(
              'How',
              style: LGText.inter(
                size: 11,
                weight: FontWeight.w800,
                color: LGColors.cyan,
              ),
            ),
            for (var i = 0; i < how.length; i++) _muted('${i + 1}. ${how[i]}'),
          ],
          for (final n in notes) ...[
            const SizedBox(height: 4),
            Text(n, style: LGText.inter(size: 11.5, color: LGColors.warning)),
          ],
          Wrap(
            children: [
              if (show != null)
                _Chip(
                  icon: Icons.near_me_rounded,
                  label: 'Show me',
                  onTap: () => host.showMe(show),
                ),
              if (walk != null)
                _Chip(
                  icon: Icons.route_rounded,
                  label: 'Walk me through',
                  onTap: () => host.startTour('${walk['id']}'),
                ),
              if (compact)
                _Chip(
                  icon: Icons.info_outline_rounded,
                  label: 'Explain',
                  onTap: () => host.ask('What is ${card['title']}?'),
                ),
            ],
          ),
        ],
      ),
    );
  }
}
