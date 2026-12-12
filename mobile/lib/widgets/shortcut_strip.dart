// A row of compact shortcuts under a tab's header: the few tools that belong
// to that tab (Inbox: requests; Leads: customers, deals, tasks…), so no one
// tab has to carry every tool in the app.
import 'package:flutter/material.dart';

import '../theme.dart';

class LGShortcut {
  const LGShortcut({
    required this.icon,
    required this.title,
    required this.detail,
    required this.color,
    required this.onTap,
  });
  final IconData icon;
  final String title, detail;
  final Color color;
  final VoidCallback onTap;
}

class LGShortcutStrip extends StatelessWidget {
  const LGShortcutStrip({super.key, required this.items});
  final List<LGShortcut> items;

  @override
  Widget build(BuildContext context) {
    if (items.isEmpty) return const SizedBox.shrink();
    // Up to three share the width; more scroll sideways in one row.
    if (items.length <= 3) {
      return Row(
        children: [
          for (var i = 0; i < items.length; i++) ...[
            if (i > 0) const SizedBox(width: 8),
            Expanded(child: _ShortcutCard(item: items[i])),
          ],
        ],
      );
    }
    return SizedBox(
      height: 64,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: items.length,
        separatorBuilder: (_, _) => const SizedBox(width: 8),
        itemBuilder: (_, i) => SizedBox(width: 148, child: _ShortcutCard(item: items[i])),
      ),
    );
  }
}

class _ShortcutCard extends StatelessWidget {
  const _ShortcutCard({required this.item});
  final LGShortcut item;

  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    label: '${item.title}. ${item.detail}',
    excludeSemantics: true,
    child: Material(
      color: LGColors.surface,
      borderRadius: BorderRadius.circular(14),
      child: InkWell(
        onTap: item.onTap,
        borderRadius: BorderRadius.circular(14),
        child: Container(
          height: 64,
          padding: const EdgeInsets.symmetric(horizontal: 10),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: LGColors.border),
          ),
          child: Row(
            children: [
              Container(
                width: 32,
                height: 32,
                decoration: BoxDecoration(
                  color: item.color.withValues(alpha: .14),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Icon(item.icon, size: 17, color: item.color),
              ),
              const SizedBox(width: 9),
              Expanded(
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(item.title,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: LGText.inter(size: 12.5, weight: FontWeight.w700)),
                    const SizedBox(height: 2),
                    Text(item.detail,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: LGText.inter(size: 10.5, color: item.color)),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    ),
  );
}
