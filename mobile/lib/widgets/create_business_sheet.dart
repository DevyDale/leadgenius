import 'package:leadgenius_mobile/widgets/app_loader.dart';
import 'package:flutter/material.dart';

import '../services/dashboard_api.dart';
import '../theme.dart';

/// Website setup stays scrollable when the keyboard reduces available height.
class CreateBusinessSheet extends StatefulWidget {
  const CreateBusinessSheet({super.key, required this.onCreate});

  final Future<void> Function(
    String name,
    String websiteUrl, {
    bool confirmPriceChange,
  })
  onCreate;

  @override
  State<CreateBusinessSheet> createState() => _CreateBusinessSheetState();
}

class _CreateBusinessSheetState extends State<CreateBusinessSheet> {
  static const _accent = Color(0xFF63E8F5);
  static const _background = Color(0xFF090C10);
  final _name = TextEditingController();
  final _url = TextEditingController();
  final _form = GlobalKey<FormState>();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _url.dispose();
    super.dispose();
  }

  Future<void> _create({bool confirmPriceChange = false}) async {
    if (_busy || !_form.currentState!.validate()) return;
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.onCreate(
        _name.text.trim(),
        _url.text.trim(),
        confirmPriceChange: confirmPriceChange,
      );
      if (mounted) Navigator.of(context).pop();
    } on PriceChangeRequiredException catch (e) {
      if (!mounted) return;
      setState(() => _busy = false);
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          backgroundColor: _background,
          title: const Text('This changes your subscription'),
          content: Text(
            'Adding this business moves you to ${e.locationCount} locations '
            'on the ${e.tierLabel} plan - your subscription becomes '
            '${e.priceDisplay}/month. Continue?',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('Cancel'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('Continue'),
            ),
          ],
        ),
      );
      if (confirmed == true) {
        await _create(confirmPriceChange: true);
      }
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = 'Couldn’t create your receptionist. Please try again.';
      });
    }
  }

  @override
  Widget build(BuildContext context) => AnimatedPadding(
    duration: MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 180),
    curve: Curves.easeOut,
    padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
    child: SingleChildScrollView(
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      padding: EdgeInsets.fromLTRB(
        24,
        12,
        24,
        24 + MediaQuery.paddingOf(context).bottom,
      ),
      child: Form(
        key: _form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Center(
              child: Container(
                width: 36,
                height: 4,
                decoration: BoxDecoration(
                  color: const Color(0xFF343A42),
                  borderRadius: BorderRadius.circular(4),
                ),
              ),
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: Text(
                    'YOUR AI RECEPTIONIST',
                    style: LGText.inter(
                      size: 11,
                      weight: FontWeight.w700,
                      color: _accent,
                    ).copyWith(letterSpacing: 1.3),
                  ),
                ),
                IconButton(
                  tooltip: 'Close',
                  onPressed: () => Navigator.of(context).pop(),
                  icon: const Icon(
                    Icons.close_rounded,
                    size: 21,
                    color: LGColors.textMuted,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              'Start with\nyour website.',
              style: LGText.inter(
                size: 32,
                weight: FontWeight.w800,
                height: 1.1,
                color: Colors.white,
              ).copyWith(letterSpacing: -1),
            ),
            const SizedBox(height: 12),
            Text(
              'We’ll learn your business and get your receptionist ready.',
              style: LGText.inter(
                size: 14,
                height: 1.55,
                color: LGColors.textMuted,
              ),
            ),
            const SizedBox(height: 28),
            _field(
              'Business name',
              _name,
              hint: 'e.g. Acme Studio',
              icon: Icons.storefront_outlined,
            ),
            const SizedBox(height: 20),
            _field(
              'Business website',
              _url,
              hint: 'https://yourbusiness.com',
              icon: Icons.language_rounded,
              website: true,
            ),
            if (_error != null) ...[
              const SizedBox(height: 16),
              Semantics(
                liveRegion: true,
                child: Text(
                  _error!,
                  style: LGText.inter(
                    size: 13,
                    height: 1.5,
                    color: const Color(0xFFFF9B9B),
                  ),
                ),
              ),
            ],
            const SizedBox(height: 28),
            FilledButton(
              onPressed: _busy ? null : _create,
              style: FilledButton.styleFrom(
                backgroundColor: _accent,
                foregroundColor: _background,
                disabledBackgroundColor: const Color(0xFF202A30),
                disabledForegroundColor: _accent,
                minimumSize: const Size.fromHeight(58),
                padding: const EdgeInsets.symmetric(
                  horizontal: 20,
                  vertical: 17,
                ),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(16),
                ),
              ),
              child: Row(
                children: [
                  if (_busy) ...[
                    const SizedBox.square(
                      dimension: 18,
                      child: AppLoader(compact: true, color: _accent),
                    ),
                    const SizedBox(width: 12),
                  ],
                  Expanded(
                    child: Text(
                      _busy ? 'Creating receptionist…' : 'Create receptionist',
                      style: LGText.inter(
                        size: 16,
                        weight: FontWeight.w700,
                        color: _busy ? _accent : _background,
                      ),
                    ),
                  ),
                  if (!_busy) const Icon(Icons.arrow_forward_rounded, size: 21),
                ],
              ),
            ),
          ],
        ),
      ),
    ),
  );

  Widget _field(
    String label,
    TextEditingController controller, {
    required String hint,
    required IconData icon,
    bool website = false,
  }) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(label, style: LGText.inter(size: 13, weight: FontWeight.w600)),
      const SizedBox(height: 9),
      TextFormField(
        controller: controller,
        enabled: !_busy,
        keyboardType: website ? TextInputType.url : TextInputType.text,
        textCapitalization: website
            ? TextCapitalization.none
            : TextCapitalization.words,
        autocorrect: !website,
        textInputAction: website ? TextInputAction.done : TextInputAction.next,
        onFieldSubmitted: website ? (_) => _create() : null,
        validator: (value) => value == null || value.trim().isEmpty
            ? (website
                  ? 'Enter your business website.'
                  : 'Enter your business name.')
            : null,
        style: LGText.inter(size: 15, color: Colors.white),
        decoration: InputDecoration(
          hintText: hint,
          hintStyle: LGText.inter(size: 14, color: LGColors.textMuted),
          prefixIcon: Icon(icon, size: 20, color: LGColors.textMuted),
          fillColor: const Color(0xFF12171D),
          filled: true,
          contentPadding: const EdgeInsets.symmetric(
            horizontal: 16,
            vertical: 18,
          ),
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(14),
            borderSide: const BorderSide(color: Color(0xFF29313A)),
          ),
          focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(14),
            borderSide: const BorderSide(color: _accent),
          ),
        ),
      ),
    ],
  );
}
