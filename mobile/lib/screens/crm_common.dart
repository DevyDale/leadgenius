// Pieces shared by the Sales and Follow-ups screens (LeadGenius 3.0 Phase 2).
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';

String crmError(Object e, String fallback) => e is ApiException ? e.message : fallback;

String crmWhen(DateTime? d) => d == null ? '' : DateFormat('d MMM y, HH:mm').format(d);

String crmDay(DateTime? d) => d == null ? '' : DateFormat('d MMM y').format(d);

Widget crmPill(String label, Color color) => Container(
  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
  decoration: BoxDecoration(
    color: color.withValues(alpha: .15),
    borderRadius: BorderRadius.circular(99),
  ),
  child: Text(label, style: LGText.inter(size: 11, color: color, weight: FontWeight.w600)),
);

Color dealStatusColor(String status) => switch (status) {
  'WON' => LGColors.green,
  'LOST' => LGColors.danger,
  _ => LGColors.cyan,
};

String dealStatusLabel(String status) => switch (status) {
  'WON' => 'Won',
  'LOST' => 'Lost',
  _ => 'Open',
};

class CrmSection extends StatelessWidget {
  final String title;
  final String? subtitle;
  final List<Widget> children;
  const CrmSection({super.key, required this.title, this.subtitle, required this.children});
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 12),
    child: Material(
      color: LGColors.surfaceAlt,
      borderRadius: BorderRadius.circular(16),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: LGText.inter(size: 15, weight: FontWeight.w700)),
            if (subtitle != null)
              Padding(
                padding: const EdgeInsets.only(top: 4),
                child: Text(subtitle!, style: LGText.inter(size: 12, color: LGColors.textMuted)),
              ),
            const SizedBox(height: 8),
            ...children,
          ],
        ),
      ),
    ),
  );
}

/// A line of muted text, for empty states and explanations.
Widget crmNote(String text, {Color color = LGColors.textMuted}) => Padding(
  padding: const EdgeInsets.symmetric(vertical: 6),
  child: Text(text, style: LGText.inter(size: 13, color: color)),
);

Future<DateTime?> pickCrmDateTime(BuildContext context, {DateTime? initial}) async {
  final now = DateTime.now();
  final start = initial ?? now.add(const Duration(days: 1));
  final date = await showDatePicker(
    context: context,
    initialDate: start,
    firstDate: now.subtract(const Duration(days: 365)),
    lastDate: now.add(const Duration(days: 365 * 3)),
  );
  if (date == null || !context.mounted) return null;
  final time = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(start));
  if (time == null) return null;
  return DateTime(date.year, date.month, date.day, time.hour, time.minute);
}

/// A tappable field showing a chosen date and time.
class CrmDateTimeField extends StatelessWidget {
  final String label;
  final DateTime? value;
  final ValueChanged<DateTime> onChanged;
  final String? errorText;
  const CrmDateTimeField({super.key, required this.label, required this.value, required this.onChanged, this.errorText});
  @override
  Widget build(BuildContext context) => InkWell(
    onTap: () async {
      final picked = await pickCrmDateTime(context, initial: value);
      if (picked != null) onChanged(picked);
    },
    child: InputDecorator(
      decoration: InputDecoration(labelText: label, errorText: errorText, prefixIcon: const Icon(Icons.event_rounded)),
      child: Text(value == null ? 'Choose' : crmWhen(value), style: LGText.inter(size: 14)),
    ),
  );
}

Widget crmErrorText(String? error) => error == null
    ? const SizedBox.shrink()
    : Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Text(error, style: LGText.inter(size: 12, color: LGColors.danger)),
      );

/// Mark a follow-up done, with what happened and optionally the next one.
/// Pops true when it was recorded.
class CompleteFollowUpDialog extends StatefulWidget {
  final int businessId;
  final FollowUpItem followUp;
  const CompleteFollowUpDialog({super.key, required this.businessId, required this.followUp});
  @override
  State<CompleteFollowUpDialog> createState() => _CompleteFollowUpDialogState();
}

class _CompleteFollowUpDialogState extends State<CompleteFollowUpDialog> {
  final _notes = TextEditingController();
  final _nextTitle = TextEditingController();
  bool _scheduleNext = false;
  DateTime? _nextDue;
  Map<String, String> _fields = const {};
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _notes.dispose();
    _nextTitle.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_scheduleNext && _nextDue == null) {
      setState(() => _error = 'Choose when the next follow-up is due.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _fields = const {};
    });
    try {
      await DashboardApi.instance.completeFollowUp(
        widget.businessId,
        widget.followUp.id,
        notes: _notes.text.trim(),
        nextTitle: _nextTitle.text.trim().isEmpty ? widget.followUp.title : _nextTitle.text.trim(),
        nextDue: _scheduleNext ? _nextDue : null,
      );
      if (mounted) Navigator.of(context).pop(true);
    } on FieldErrors catch (e) {
      setState(() {
        _fields = e.fields;
        _error = e.message;
      });
    } catch (e) {
      setState(() => _error = crmError(e, 'Could not complete it.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Mark as done'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(widget.followUp.title, style: LGText.inter(size: 14, weight: FontWeight.w600)),
          const SizedBox(height: 8),
          TextField(
            controller: _notes,
            minLines: 1,
            maxLines: 4,
            decoration: InputDecoration(labelText: 'What happened? (optional)', errorText: _fields['notes']),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: _scheduleNext,
            onChanged: (v) => setState(() => _scheduleNext = v),
            title: Text('Schedule the next follow-up', style: LGText.inter(size: 14)),
          ),
          if (_scheduleNext) ...[
            TextField(
              controller: _nextTitle,
              decoration: InputDecoration(labelText: 'Next follow-up', hintText: widget.followUp.title),
            ),
            const SizedBox(height: 8),
            CrmDateTimeField(
              label: 'Due',
              value: _nextDue,
              errorText: _fields['next'],
              onChanged: (v) => setState(() => _nextDue = v),
            ),
          ],
          if (_fields.isEmpty || _error != null) crmErrorText(_error),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
      FilledButton(onPressed: _busy ? null : _save, child: const Text('Mark done')),
    ],
  );
}

/// Add a follow-up, optionally on a deal. Pops true when created.
class AddFollowUpDialog extends StatefulWidget {
  final int businessId;
  final int? dealId;
  const AddFollowUpDialog({super.key, required this.businessId, this.dealId});
  @override
  State<AddFollowUpDialog> createState() => _AddFollowUpDialogState();
}

class _AddFollowUpDialogState extends State<AddFollowUpDialog> {
  static const _kinds = {
    'CALL': 'Call',
    'EMAIL': 'Email',
    'MEETING': 'Meeting',
    'CHECK_IN': 'Check in',
    'PROPOSAL': 'Send proposal',
    'TASK': 'Other task',
  };
  final _title = TextEditingController();
  String _kind = 'CALL';
  DateTime? _due;
  Map<String, String> _fields = const {};
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _title.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (_title.text.trim().isEmpty || _due == null) {
      setState(() => _error = 'Say what needs doing and when.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _fields = const {};
    });
    try {
      await DashboardApi.instance.createFollowUp(
        widget.businessId,
        title: _title.text.trim(),
        dueAt: _due!,
        dealId: widget.dealId,
        kind: _kind,
      );
      if (mounted) Navigator.of(context).pop(true);
    } on FieldErrors catch (e) {
      setState(() {
        _fields = e.fields;
        _error = e.message;
      });
    } catch (e) {
      setState(() => _error = crmError(e, 'Could not add the follow-up.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('New follow-up'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            controller: _title,
            decoration: InputDecoration(labelText: 'What needs doing?', errorText: _fields['title']),
          ),
          const SizedBox(height: 8),
          DropdownButtonFormField<String>(
            initialValue: _kind,
            dropdownColor: LGColors.surfaceAlt,
            decoration: const InputDecoration(labelText: 'Type'),
            items: [for (final e in _kinds.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
            onChanged: (v) => setState(() => _kind = v ?? 'TASK'),
          ),
          const SizedBox(height: 8),
          CrmDateTimeField(
            label: 'Due',
            value: _due,
            errorText: _fields['due_at'],
            onChanged: (v) => setState(() => _due = v),
          ),
          crmErrorText(_error),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Cancel')),
      FilledButton(onPressed: _busy ? null : _save, child: const Text('Add')),
    ],
  );
}
