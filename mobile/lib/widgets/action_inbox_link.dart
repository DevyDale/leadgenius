import 'package:flutter/material.dart';
import '../screens/notifications_screen.dart';
import '../theme.dart';

/// Opens the matching cross-business queue with its existing actions.
class ActionInboxLink extends StatelessWidget {
  const ActionInboxLink({
    super.key,
    required this.title,
    required this.subtitle,
    required this.icon,
    required this.tab,
  });
  final String title, subtitle;
  final IconData icon;
  final int tab;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: Material(
      color: LGColors.surface,
      borderRadius: BorderRadius.circular(16),
      child: ListTile(
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: const BorderSide(color: LGColors.border),
        ),
        leading: Icon(icon, color: LGColors.cyan),
        title: Text(
          title,
          style: LGText.inter(size: 13, weight: FontWeight.w600),
        ),
        subtitle: Text(
          subtitle,
          style: LGText.inter(size: 11, color: LGColors.textMuted),
        ),
        trailing: const Icon(Icons.chevron_right_rounded, size: 20),
        onTap: () => Navigator.of(context).push(
          MaterialPageRoute(
            builder: (_) => NotificationsScreen(initialTab: tab),
          ),
        ),
      ),
    ),
  );
}
