import 'package:leadgenius_mobile/widgets/app_loader.dart';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import '../../theme.dart';

/// Bundled verbatim from the website by tool/sync_legal.py, available offline.
class TermsScreen extends StatefulWidget {
  const TermsScreen({super.key, this.initialSection = 'tos'});
  final String initialSection;

  @override
  State<TermsScreen> createState() => _TermsScreenState();
}

class _TermsScreenState extends State<TermsScreen> {
  final _keys = <String, GlobalKey>{};
  List<Map<String, dynamic>>? _blocks;
  bool _failed = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final text = await rootBundle.loadString('assets/legal.json');
      final blocks = (jsonDecode(text) as List).cast<Map<String, dynamic>>();
      for (final block in blocks.where((b) => b['type'] == 'h2')) {
        _keys[block['section'] as String] = GlobalKey();
      }
      if (!mounted) return;
      setState(() {
        _blocks = blocks;
        _failed = false;
      });
      WidgetsBinding.instance.addPostFrameCallback(
        (_) => _jump(widget.initialSection),
      );
    } catch (_) {
      if (mounted) setState(() => _failed = true);
    }
  }

  void _jump(String section) {
    if (!mounted) return;
    final target = _keys[section]?.currentContext;
    if (target != null) Scrollable.ensureVisible(target);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xFF090C10),
    appBar: AppBar(
      backgroundColor: const Color(0xFF090C10),
      title: Text(
        'Terms & privacy',
        style: LGText.inter(size: 18, weight: FontWeight.w700),
      ),
      actions: [
        if (_blocks != null)
          PopupMenuButton<String>(
            tooltip: 'Jump to section',
            icon: const Icon(Icons.list_rounded),
            onSelected: _jump,
            itemBuilder: (_) => [
              for (final b in _blocks!.where((b) => b['type'] == 'h2'))
                PopupMenuItem(
                  value: b['section'] as String,
                  child: Text(b['text'] as String),
                ),
            ],
          ),
      ],
    ),
    body: _failed
        ? Center(
            child: TextButton(
              onPressed: _load,
              child: const Text('Couldn’t load policies. Retry'),
            ),
          )
        : _blocks == null
        ? const Center(child: AppLoader())
        : SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(24, 16, 24, 48),
            child: SelectionArea(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (final b in _blocks!)
                    Padding(
                      key: b['type'] == 'h2' ? _keys[b['section']] : null,
                      padding: EdgeInsets.only(
                        top: b['type'] == 'h2' ? 28 : 0,
                        bottom: 14,
                      ),
                      child: Text(
                        '${b['type'] == 'li' ? '• ' : ''}${b['text']}',
                        style: LGText.inter(
                          size: switch (b['type']) {
                            'h1' => 26,
                            'h2' => 22,
                            'h3' => 17,
                            _ => 14,
                          },
                          weight: ['h1', 'h2', 'h3'].contains(b['type'])
                              ? FontWeight.w700
                              : FontWeight.w400,
                          color: b['type'] == 'h2'
                              ? const Color(0xFF63E8F5)
                              : LGColors.textPrimary,
                          height: 1.6,
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
  );
}
