import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../theme.dart';

/// The website's cyan/purple/pink outlined cards, adapted to phone widths.
class DashboardPanel extends StatelessWidget {
  const DashboardPanel({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(18),
  });
  final Widget child;
  final EdgeInsetsGeometry padding;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(.7),
    decoration: BoxDecoration(
      gradient: const LinearGradient(
        colors: [LGColors.cyan, LGColors.purple, LGColors.pink],
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
      ),
      borderRadius: BorderRadius.circular(20),
    ),
    child: Container(
      padding: padding,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(19.3),
        gradient: const LinearGradient(
          colors: [Color(0xFF101929), Color(0xFF192131)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
      ),
      child: child,
    ),
  );
}

class DashboardHeading extends StatelessWidget {
  const DashboardHeading(this.title, this.subtitle, {super.key});
  final String title, subtitle;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      GradientText(title, style: LGText.orbitron(size: 23, height: 1.3)),
      const SizedBox(height: 8),
      Text(
        subtitle,
        style: LGText.inter(size: 13, height: 1.5, color: LGColors.textMuted),
      ),
    ],
  );
}

class DashboardMetrics extends StatelessWidget {
  const DashboardMetrics({
    super.key,
    required this.items,
    this.singleRow = false,
    this.compact = false,
  });
  final bool singleRow;
  final bool compact;
  final List<({String label, String value, String detail})> items;
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final columns =
          constraints.maxWidth >= 700 ||
              (items.length == 3 &&
                  constraints.maxWidth >= 340 &&
                  MediaQuery.textScalerOf(context).scale(1) < 1.3)
          ? items.length
          : 2;
      Widget card(int index) {
        final item = items[index];
        return DashboardPanel(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                item.label,
                style: LGText.inter(size: 12, color: LGColors.textMuted),
              ),
              const SizedBox(height: 10),
              GradientText(item.value, style: LGText.orbitron(size: 24)),
              if (item.detail.isNotEmpty) ...[
                const SizedBox(height: 8),
                Text(
                  item.detail,
                  style: LGText.inter(
                    size: 11,
                    height: 1.4,
                    color: LGColors.textMuted,
                  ),
                ),
              ],
            ],
          ),
        );
      }

      if (singleRow && compact) {
        const labels = {
          'Leads captured': 'Leads',
          'Active opportunities': 'Active',
          'Customers won': 'Won',
          'Conversations': 'Chats',
        };
        return Container(
          padding: const EdgeInsets.symmetric(vertical: 18),
          decoration: BoxDecoration(
            color: LGColors.surface,
            borderRadius: BorderRadius.circular(18),
            border: Border.all(color: LGColors.border),
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (var i = 0; i < items.length; i++)
                Expanded(
                  child: Semantics(
                    label: '${items[i].label}: ${items[i].value}',
                    excludeSemantics: true,
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 6),
                      decoration: BoxDecoration(
                        border: i == 0
                            ? null
                            : const Border(
                                left: BorderSide(color: LGColors.border),
                              ),
                      ),
                      child: Column(
                        children: [
                          FittedBox(
                            fit: BoxFit.scaleDown,
                            child: Text(
                              items[i].value,
                              style: LGText.inter(
                                size: 28,
                                weight: FontWeight.w700,
                                color: i == 0
                                    ? LGColors.cyan
                                    : LGColors.textPrimary,
                              ),
                            ),
                          ),
                          const SizedBox(height: 8),
                          Text(
                            labels[items[i].label] ?? items[i].label,
                            textAlign: TextAlign.center,
                            style: LGText.inter(
                              size: 11,
                              color: LGColors.textMuted,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
            ],
          ),
        );
      }

      if (singleRow) {
        final width =
            ((constraints.maxWidth - (items.length - 1) * 10) / items.length)
                .clamp(compact ? 128.0 : 160.0, double.infinity);
        return SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (var i = 0; i < items.length; i++) ...[
                  if (i > 0) const SizedBox(width: 10),
                  SizedBox(width: width, child: card(i)),
                ],
              ],
            ),
          ),
        );
      }

      return Column(
        children: [
          for (var row = 0; row < items.length; row += columns) ...[
            if (row > 0) const SizedBox(height: 10),
            IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (
                    var col = 0;
                    col < columns && row + col < items.length;
                    col++
                  ) ...[
                    if (col > 0) const SizedBox(width: 10),
                    Expanded(child: card(row + col)),
                  ],
                ],
              ),
            ),
          ],
        ],
      );
    },
  );
}

const dashboardStages = [
  'NEW',
  'CONTACTED',
  'QUALIFIED',
  'BOOKED',
  'WON',
  'LOST',
];
const dashboardStageColors = [
  LGColors.cyan,
  LGColors.purple,
  LGColors.pink,
  LGColors.warning,
  LGColors.green,
  Color(0xFF64748B),
];
Color dashboardStageColor(String stage) {
  final index = dashboardStages.indexOf(stage);
  return index < 0 ? LGColors.textMuted : dashboardStageColors[index];
}

class DashboardPipeline extends StatelessWidget {
  const DashboardPipeline({
    super.key,
    required this.stages,
    required this.total,
    this.compact = false,
  });
  final bool compact;
  final Map<String, int> stages;
  final int total;
  @override
  Widget build(BuildContext context) => compact
      ? _CompactPipeline(stages: stages, total: total)
      : DashboardPanel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Where your leads stand',
                style: LGText.orbitron(
                  size: 16,
                  color: LGColors.cyan,
                  height: 1.4,
                ),
              ),
              if (!compact) ...[
                const SizedBox(height: 8),
                Text(
                  'See which opportunities are moving towards a sale.',
                  style: LGText.inter(
                    size: 12,
                    height: 1.5,
                    color: LGColors.textMuted,
                  ),
                ),
              ],
              SizedBox(height: compact ? 16 : 24),
              LayoutBuilder(
                builder: (context, constraints) {
                  final ring = Center(
                    child: Semantics(
                      label: '$total total leads',
                      child: SizedBox.square(
                        dimension: compact ? 112 : 144,
                        child: CustomPaint(
                          painter: _PipelineRing([
                            for (final s in dashboardStages) stages[s] ?? 0,
                          ]),
                          child: Center(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                GradientText(
                                  '$total',
                                  style: LGText.orbitron(size: 28),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  'Total leads',
                                  style: LGText.inter(
                                    size: 11,
                                    color: LGColors.textMuted,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ),
                  );
                  final legend = Column(
                    children: [
                      for (var i = 0; i < dashboardStages.length; i++)
                        Padding(
                          padding: EdgeInsets.symmetric(
                            vertical: compact ? 5 : 8,
                          ),
                          child: Row(
                            children: [
                              Icon(
                                Icons.circle,
                                size: 8,
                                color: dashboardStageColors[i],
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Text(
                                  '${dashboardStages[i][0]}${dashboardStages[i].substring(1).toLowerCase()}',
                                  style: LGText.inter(
                                    size: 12,
                                    color: LGColors.textMuted,
                                  ),
                                ),
                              ),
                              Text(
                                '${stages[dashboardStages[i]] ?? 0}',
                                style: LGText.inter(
                                  size: 12,
                                  weight: FontWeight.w700,
                                ),
                              ),
                              SizedBox(
                                width: 44,
                                child: Text(
                                  '${total == 0 ? 0 : ((stages[dashboardStages[i]] ?? 0) / total * 100).round()}%',
                                  textAlign: TextAlign.right,
                                  style: LGText.inter(
                                    size: 11,
                                    color: LGColors.textMuted,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                    ],
                  );
                  return constraints.maxWidth >= (compact ? 300 : 340) &&
                          MediaQuery.textScalerOf(context).scale(1) < 1.4
                      ? Row(
                          children: [
                            ring,
                            SizedBox(width: compact ? 16 : 24),
                            Expanded(child: legend),
                          ],
                        )
                      : Column(
                          children: [ring, const SizedBox(height: 18), legend],
                        );
                },
              ),
              if (total == 0) ...[
                const SizedBox(height: 12),
                Text(
                  'Your first captured lead will appear here. No leads yet.',
                  style: LGText.inter(
                    size: 12,
                    height: 1.5,
                    color: LGColors.textMuted,
                  ),
                ),
              ],
            ],
          ),
        );
}

class _CompactPipeline extends StatelessWidget {
  const _CompactPipeline({required this.stages, required this.total});
  final Map<String, int> stages;
  final int total;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(20),
    decoration: BoxDecoration(
      color: LGColors.surface,
      borderRadius: BorderRadius.circular(20),
      border: Border.all(color: LGColors.border),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Where your leads stand',
          style: LGText.inter(size: 18, weight: FontWeight.w700),
        ),
        const SizedBox(height: 24),
        Center(
          child: Semantics(
            label: '$total total leads',
            child: SizedBox.square(
              dimension: 164,
              child: CustomPaint(
                painter: _PipelineRing([
                  for (final stage in dashboardStages) stages[stage] ?? 0,
                ]),
                child: Center(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        '$total',
                        style: LGText.inter(size: 34, weight: FontWeight.w700),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        'Total leads',
                        style: LGText.inter(
                          size: 12,
                          color: LGColors.textMuted,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
        const SizedBox(height: 24),
        LayoutBuilder(
          builder: (context, constraints) {
            final columns =
                constraints.maxWidth >= 300 &&
                    MediaQuery.textScalerOf(context).scale(1) < 1.3
                ? 2
                : 1;
            final width = (constraints.maxWidth - (columns - 1) * 20) / columns;
            return Wrap(
              spacing: 20,
              runSpacing: 16,
              children: [
                for (var i = 0; i < dashboardStages.length; i++)
                  SizedBox(
                    width: width,
                    child: Row(
                      children: [
                        Container(
                          width: 7,
                          height: 7,
                          decoration: BoxDecoration(
                            color: dashboardStageColors[i],
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            '${dashboardStages[i][0]}${dashboardStages[i].substring(1).toLowerCase()}',
                            style: LGText.inter(size: 12),
                          ),
                        ),
                        const SizedBox(width: 4),
                        Text(
                          '${stages[dashboardStages[i]] ?? 0}',
                          style: LGText.inter(
                            size: 12,
                            weight: FontWeight.w700,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Text(
                          '${total == 0 ? 0 : ((stages[dashboardStages[i]] ?? 0) / total * 100).round()}%',
                          style: LGText.inter(
                            size: 10,
                            color: LGColors.textMuted,
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            );
          },
        ),
        if (total == 0) ...[
          const SizedBox(height: 22),
          Text(
            'Your first captured lead will appear here.',
            style: LGText.inter(
              size: 12,
              height: 1.5,
              color: LGColors.textMuted,
            ),
          ),
        ],
      ],
    ),
  );
}

class _PipelineRing extends CustomPainter {
  const _PipelineRing(this.values);
  final List<int> values;
  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 20;
    final rect = Rect.fromLTWH(10, 10, size.width - 20, size.height - 20);
    canvas.drawArc(rect, 0, math.pi * 2, false, paint..color = LGColors.border);
    final sum = values.fold<int>(0, (a, b) => a + b);
    if (sum == 0) return;
    var start = -math.pi / 2;
    for (var i = 0; i < values.length; i++) {
      final sweep = values[i] / sum * math.pi * 2;
      canvas.drawArc(
        rect,
        start,
        sweep,
        false,
        paint..color = dashboardStageColors[i],
      );
      start += sweep;
    }
  }

  @override
  bool shouldRepaint(_PipelineRing oldDelegate) =>
      oldDelegate.values.toString() != values.toString();
}
