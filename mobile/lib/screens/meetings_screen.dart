// Mirrors receptionist.html's Meetings page - internal scheduling only,
// explicitly not synced to a real calendar (same caveat shown on web). Was
// entirely missing from mobile.
import 'package:flutter/material.dart';

import '../services/api_client.dart';
import '../services/outbound_api.dart';
import '../theme.dart';

class MeetingsScreen extends StatefulWidget {
  const MeetingsScreen({super.key});

  @override
  State<MeetingsScreen> createState() => _MeetingsScreenState();
}

class _MeetingsScreenState extends State<MeetingsScreen> {
  Future<List<Meeting>>? _future;

  @override
  void initState() {
    super.initState();
    _future = OutboundApi.instance.listMeetings();
  }

  Future<void> _refresh() async {
    final future = OutboundApi.instance.listMeetings();
    setState(() {
      _future = future;
    });
    await future;
  }

  Future<void> _cancel(Meeting meeting) async {
    try {
      await OutboundApi.instance.cancelMeeting(meeting.id);
      if (mounted) await _refresh();
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }
  }

  Color _statusColor(String status) => switch (status) {
    'CANCELLED' => LGColors.danger,
    'COMPLETED' => LGColors.green,
    'NO_SHOW' => LGColors.warning,
    _ => LGColors.cyan,
  };

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      color: LGColors.cyan,
      onRefresh: _refresh,
      child: FutureBuilder<List<Meeting>>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator(color: LGColors.cyan));
          }
          final meetings = snapshot.data ?? [];
          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
            physics: const AlwaysScrollableScrollPhysics(),
            children: [
              Row(
                children: [
                  const LGIconBadge(icon: Icons.event_available_rounded, size: 28),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text('Meetings', style: LGText.orbitron(size: 17)),
                        Text(
                          'Internal scheduling - not synced to a real calendar',
                          style: LGText.inter(size: 11, color: LGColors.textMuted),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: LGColors.warning.withValues(alpha: .1),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.info_outline_rounded, size: 16, color: LGColors.warning),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        "These meetings are tracked here only - they won't appear on Google/Outlook calendars.",
                        style: LGText.inter(size: 11.5, color: LGColors.textMuted),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 16),
              if (meetings.isEmpty)
                const LGEmptyState(
                  icon: Icons.event_busy_rounded,
                  title: 'No meetings yet',
                  subtitle: 'Meetings booked through campaigns or the AI show up here.',
                )
              else
                for (final meeting in meetings)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Material(
                      color: LGColors.surfaceAlt,
                      borderRadius: BorderRadius.circular(14),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    meeting.title,
                                    style: LGText.inter(size: 14, weight: FontWeight.w700),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    meeting.leadName.isNotEmpty
                                        ? meeting.leadName
                                        : meeting.attendeeName,
                                    style: LGText.inter(size: 12, color: LGColors.textMuted),
                                  ),
                                  const SizedBox(height: 4),
                                  Text(
                                    '${meeting.meetingDatetime.toLocal()}'.split('.').first,
                                    style: LGText.inter(size: 11.5, color: LGColors.textMuted),
                                  ),
                                ],
                              ),
                            ),
                            Column(
                              crossAxisAlignment: CrossAxisAlignment.end,
                              children: [
                                LGStatusPill(
                                  label: meeting.status,
                                  color: _statusColor(meeting.status),
                                ),
                                if (meeting.status == 'SCHEDULED' ||
                                    meeting.status == 'CONFIRMED')
                                  TextButton(
                                    onPressed: () => _cancel(meeting),
                                    child: Text(
                                      'Cancel',
                                      style: TextStyle(color: LGColors.danger),
                                    ),
                                  ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
            ],
          );
        },
      ),
    );
  }
}
