import 'package:flutter/material.dart';
import '../theme.dart';

class FloatingNavigation extends StatelessWidget {
  final int selectedIndex;
  final ValueChanged<int> onSelected;
  final List<({String label, IconData icon})> destinations;
  const FloatingNavigation({
    super.key,
    required this.selectedIndex,
    required this.onSelected,
    required this.destinations,
  });

  @override
  Widget build(BuildContext context) => SafeArea(
    top: false,
    minimum: const EdgeInsets.fromLTRB(20, 10, 20, 12),
    child: Center(
      heightFactor: 1,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 460),
        child: DecoratedBox(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(30),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withValues(alpha: .3),
                blurRadius: 24,
                offset: const Offset(0, 8),
              ),
            ],
          ),
          child: Material(
            color: LGColors.surface,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(30),
              side: const BorderSide(color: LGColors.border),
            ),
            clipBehavior: Clip.antiAlias,
            child: SizedBox(
              height: 72,
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final slot = constraints.maxWidth / destinations.length;
                  return Stack(
                    children: [
                      AnimatedPositioned(
                        duration: MediaQuery.disableAnimationsOf(context)
                            ? Duration.zero
                            : const Duration(milliseconds: 240),
                        curve: Curves.easeOutCubic,
                        top: 10,
                        left: slot * selectedIndex + (slot - 22) / 2,
                        child: Container(
                          width: 22,
                          height: 4,
                          decoration: BoxDecoration(
                            color: LGColors.cyan,
                            borderRadius: BorderRadius.circular(4),
                          ),
                        ),
                      ),
                      Row(
                        children: [
                          for (var i = 0; i < destinations.length; i++)
                            Expanded(
                              child: Semantics(
                                label: destinations[i].label,
                                selected: i == selectedIndex,
                                button: true,
                                // The label is read once, from Semantics above.
                                child: Tooltip(
                                  message: destinations[i].label,
                                  excludeFromSemantics: true,
                                  child: InkWell(
                                    onTap: () => onSelected(i),
                                    child: SizedBox(
                                      height: 72,
                                      child: Padding(
                                        padding: const EdgeInsets.only(top: 10),
                                        child: Column(
                                          mainAxisAlignment: MainAxisAlignment.center,
                                          children: [
                                            Icon(
                                              destinations[i].icon,
                                              size: 23,
                                              color: i == selectedIndex
                                                  ? LGColors.textPrimary
                                                  : LGColors.textMuted,
                                            ),
                                            const SizedBox(height: 4),
                                            Text(
                                              destinations[i].label,
                                              semanticsLabel: '',
                                              maxLines: 1,
                                              overflow: TextOverflow.clip,
                                              textScaler: TextScaler.noScaling,
                                              style: LGText.inter(
                                                size: 10,
                                                weight: i == selectedIndex ? FontWeight.w700 : FontWeight.w500,
                                                color: i == selectedIndex ? LGColors.cyan : LGColors.textMuted,
                                              ),
                                            ),
                                          ],
                                        ),
                                      ),
                                    ),
                                  ),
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
          ),
        ),
      ),
    ),
  );
}
