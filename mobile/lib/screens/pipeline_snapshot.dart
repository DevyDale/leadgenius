import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';

/// Uses lead stages rather than sample percentages or inferred conversions.
class PipelineSnapshot extends StatelessWidget {
  final List<CapturedLead> leads;
  const PipelineSnapshot({super.key, required this.leads});
  static const stages = [
    'NEW',
    'CONTACTED',
    'QUALIFIED',
    'BOOKED',
    'WON',
    'LOST',
  ];
  static const colors = [
    LGColors.cyan,
    LGColors.purple,
    LGColors.pink,
    LGColors.warning,
    LGColors.green,
    LGColors.textMuted,
  ];
  @override
  Widget build(BuildContext context) {
    final counts = [
      for (final stage in stages) leads.where((l) => l.status == stage).length,
    ];
    final known = counts.fold(0, (a, b) => a + b);
    final values = [...counts, if (known < leads.length) leads.length - known];
    final palette = [...colors, LGColors.surfaceAlt];
    return LGPanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Your lead pipeline', style: LGText.orbitron(size: 16)),
          const SizedBox(height: 6),
          Text(
            'All time · where your opportunities stand',
            style: LGText.inter(size: 12, color: LGColors.textMuted),
          ),
          const SizedBox(height: 24),
          Center(
            child: Semantics(
              label: '${leads.length} total leads',
              child: SizedBox(
                width: 152,
                height: 152,
                child: CustomPaint(
                  painter: _Ring(values, palette),
                  child: Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          '${leads.length}',
                          style: LGText.orbitron(size: 30),
                        ),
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
          Wrap(
            spacing: 16,
            runSpacing: 12,
            children: [
              for (var i = 0; i < values.length; i++)
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.circle, size: 8, color: palette[i]),
                    const SizedBox(width: 6),
                    Text(
                      '${i < stages.length ? stages[i][0] + stages[i].substring(1).toLowerCase() : 'Other'}  ${values[i]}',
                      style: LGText.inter(size: 12, color: LGColors.textMuted),
                    ),
                  ],
                ),
            ],
          ),
          if (leads.isEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 16),
              child: Text(
                'New leads will appear here as your bots capture them.',
                style: LGText.inter(size: 12, color: LGColors.textMuted),
              ),
            ),
        ],
      ),
    );
  }
}

class _Ring extends CustomPainter {
  final List<int> values;
  final List<Color> colors;
  _Ring(this.values, this.colors);
  @override
  void paint(Canvas canvas, Size size) {
    final rect = Rect.fromLTWH(8, 8, size.width - 16, size.height - 16);
    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 13;
    canvas.drawArc(
      rect,
      0,
      2 * math.pi,
      false,
      paint..color = LGColors.surfaceAlt,
    );
    final total = values.fold(0, (a, b) => a + b);
    if (total == 0) return;
    var start = -math.pi / 2;
    for (var i = 0; i < values.length; i++) {
      final sweep = values[i] / total * 2 * math.pi;
      canvas.drawArc(rect, start, sweep, false, paint..color = colors[i]);
      start += sweep;
    }
  }

  @override
  bool shouldRepaint(covariant _Ring oldDelegate) => true;
}
