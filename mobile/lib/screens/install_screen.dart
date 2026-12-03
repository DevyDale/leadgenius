// Mirrors receptionist.html's Install / Connect Website page - the one
// entry point ("Connect Website") that auto-detects the platform and walks
// through whatever that platform needs next: an OAuth redirect (Webflow), a
// downloadable plugin + pairing (WordPress), or a manual embed snippet for
// anything else. Was entirely missing from mobile - a business could not
// go from signup to a live embedded widget using only the mobile app.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';

class InstallScreen extends StatefulWidget {
  final int businessId;
  const InstallScreen({super.key, required this.businessId});

  @override
  State<InstallScreen> createState() => _InstallScreenState();
}

class _InstallScreenState extends State<InstallScreen> {
  Future<WebsiteConnection>? _future;
  Timer? _pollTimer;
  late final _urlCtrl = TextEditingController();
  Color _brandColor = LGColors.cyan;
  bool _connecting = false;
  bool _verifying = false;
  bool _activating = false;
  String? _error;
  String? _snippet;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _urlCtrl.dispose();
    super.dispose();
  }

  void _load() {
    _future = DashboardApi.instance.websiteConnection(widget.businessId)
      ..then(_afterLoad);
  }

  void _afterLoad(WebsiteConnection c) {
    if (!mounted) return;
    // Mirrors receptionist.html's auto-poll: keep checking while a
    // connection is mid-flight (not yet CONNECTED+verified, not yet
    // disconnected), so status updates (plugin paired, OAuth completed)
    // show up without the owner manually refreshing.
    final settled = c.state == 'NOT_CONNECTED' ||
        (c.state == 'CONNECTED' && c.verifiedAt != null) ||
        c.businessStatus == 'LIVE';
    _pollTimer?.cancel();
    if (!settled) {
      _pollTimer = Timer(const Duration(seconds: 5), () {
        if (mounted) setState(_load);
      });
    }
    if (c.state == 'CONNECTED' && c.verifiedAt != null && c.businessStatus != 'LIVE') {
      // Nothing to auto-verify further - ready_to_activate drives the UI.
    }
  }

  Future<void> _connect() async {
    if (_urlCtrl.text.trim().isEmpty) {
      setState(() => _error = 'Enter your website address.');
      return;
    }
    setState(() {
      _connecting = true;
      _error = null;
    });
    try {
      final hex =
          '#${_brandColor.toARGB32().toRadixString(16).substring(2)}';
      final connection = await DashboardApi.instance.connectWebsite(
        widget.businessId,
        websiteUrl: _urlCtrl.text.trim(),
        brandColor: hex,
      );
      final next = connection.nextAction;
      if (next?.type == 'redirect' && next?.url != null) {
        await launchUrl(Uri.parse(next!.url!), mode: LaunchMode.externalApplication);
      } else if (next?.type == 'manual_snippet') {
        _snippet = await DashboardApi.instance.installSnippet(widget.businessId);
      }
      if (mounted) setState(_load);
    } on ApiException catch (e) {
      if (mounted) _showConnectFailure(e.message);
    } catch (e) {
      // Not an ApiException - a raw network/parsing failure (host
      // unreachable, timed out, malformed response, etc). Surface the
      // real exception instead of a generic "could not connect" with no
      // way to tell what actually went wrong.
      if (mounted) _showConnectFailure('Could not connect this website: $e');
    } finally {
      if (mounted) setState(() => _connecting = false);
    }
  }

  void _showConnectFailure(String message) {
    ScaffoldMessenger.of(context).clearSnackBars();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        backgroundColor: Colors.amber,
        duration: const Duration(seconds: 8),
        behavior: SnackBarBehavior.floating,
        content: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            InkWell(
              onTap: () => ScaffoldMessenger.of(context).hideCurrentSnackBar(),
              borderRadius: BorderRadius.circular(16),
              child: const Padding(
                padding: EdgeInsets.only(right: 10, top: 1),
                child: Icon(Icons.close_rounded, color: Colors.black87, size: 20),
              ),
            ),
            Expanded(
              child: Text(
                message,
                style: LGText.inter(size: 13, color: Colors.black87),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _verify() async {
    setState(() => _verifying = true);
    try {
      await DashboardApi.instance.verifyWebsite(widget.businessId);
      if (mounted) setState(_load);
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    } finally {
      if (mounted) setState(() => _verifying = false);
    }
  }

  Future<void> _activate() async {
    setState(() => _activating = true);
    try {
      await DashboardApi.instance.activateWebsite(widget.businessId);
      if (mounted) {
        await context.read<AppState>().refreshSelectedBusiness();
        setState(_load);
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    } finally {
      if (mounted) setState(() => _activating = false);
    }
  }

  Future<void> _disconnect() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        backgroundColor: LGColors.surface,
        title: const Text('Disconnect this website?'),
        content: const Text(
          'Your receptionist will stop answering visitors on your site until you reconnect.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text('Disconnect', style: TextStyle(color: LGColors.danger)),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await DashboardApi.instance.disconnectWebsite(widget.businessId);
      if (mounted) setState(_load);
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: LGColors.background,
      appBar: AppBar(title: Text('Install', style: LGText.orbitron(size: 16))),
      body: FutureBuilder<WebsiteConnection>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator(color: LGColors.cyan));
          }
          final c = snapshot.data;
          if (c == null) {
            return const Center(child: Text('Could not load connection status.'));
          }
          return ListView(
            padding: const EdgeInsets.all(20),
            children: [
              if (c.state == 'NOT_CONNECTED') ..._buildConnectForm(),
              if (c.state != 'NOT_CONNECTED') ..._buildProgress(c),
            ],
          );
        },
      ),
    );
  }

  List<Widget> _buildConnectForm() {
    return [
      Text('Connect your website', style: LGText.orbitron(size: 18)),
      const SizedBox(height: 8),
      Text(
        "We'll figure out the best way to add your receptionist to your site.",
        style: LGText.inter(size: 13, color: LGColors.textMuted),
      ),
      const SizedBox(height: 20),
      TextField(
        controller: _urlCtrl,
        keyboardType: TextInputType.url,
        decoration: const InputDecoration(
          prefixIcon: Icon(Icons.language_rounded),
          hintText: 'https://yourbusiness.com',
        ),
      ),
      const SizedBox(height: 16),
      Row(
        children: [
          Text('Widget color', style: LGText.inter(size: 13, weight: FontWeight.w600)),
          const SizedBox(width: 12),
          for (final color in const [
            LGColors.cyan,
            LGColors.purple,
            LGColors.pink,
            LGColors.green,
            LGColors.warning,
          ])
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: InkWell(
                onTap: () => setState(() => _brandColor = color),
                borderRadius: BorderRadius.circular(16),
                child: Container(
                  width: 28,
                  height: 28,
                  decoration: BoxDecoration(
                    color: color,
                    shape: BoxShape.circle,
                    border: _brandColor == color
                        ? Border.all(color: Colors.white, width: 2)
                        : null,
                  ),
                ),
              ),
            ),
        ],
      ),
      if (_error != null) ...[
        const SizedBox(height: 12),
        Text(_error!, style: LGText.inter(size: 12, color: LGColors.danger)),
      ],
      const SizedBox(height: 20),
      GradientButton(
        label: 'CONNECT WEBSITE',
        loading: _connecting,
        onPressed: _connect,
      ),
      if (_snippet != null) ...[
        const SizedBox(height: 24),
        _snippetCard(_snippet!),
      ],
    ];
  }

  List<Widget> _buildProgress(WebsiteConnection c) {
    final next = c.nextAction;
    final verified = c.verifiedAt != null;
    final live = c.businessStatus == 'LIVE';
    return [
      Text('Connection status', style: LGText.orbitron(size: 18)),
      const SizedBox(height: 4),
      Text(
        c.siteUrl ?? '',
        style: LGText.inter(size: 13, color: LGColors.textMuted),
      ),
      const SizedBox(height: 20),
      _StatusSteps(state: c.state, verified: verified, live: live),
      const SizedBox(height: 24),
      if (next?.type == 'manual_install') ...[
        Text(
          'Install the connector on your WordPress site',
          style: LGText.inter(size: 14, weight: FontWeight.w700),
        ),
        const SizedBox(height: 10),
        OutlinedButton.icon(
          onPressed: () => launchUrl(
            Uri.parse('${ApiClient.baseUrl}${next!.downloadUrl}'),
            mode: LaunchMode.externalApplication,
          ),
          icon: const Icon(Icons.download_rounded),
          label: const Text('Download the connector file'),
        ),
        const SizedBox(height: 8),
        OutlinedButton.icon(
          onPressed: next?.adminUrl == null
              ? null
              : () => launchUrl(
                  Uri.parse(next!.adminUrl!),
                  mode: LaunchMode.externalApplication,
                ),
          icon: const Icon(Icons.open_in_new_rounded),
          label: const Text("Open my website's admin panel"),
        ),
        const SizedBox(height: 16),
      ],
      if (next?.type == 'redirect')
        OutlinedButton.icon(
          onPressed: () => launchUrl(
            Uri.parse(next!.url!),
            mode: LaunchMode.externalApplication,
          ),
          icon: const Icon(Icons.open_in_new_rounded),
          label: const Text('Continue authorization'),
        ),
      if (c.state == 'CONNECTED' && !verified) ...[
        const SizedBox(height: 8),
        GradientButton(
          label: 'CHECK CONNECTION',
          loading: _verifying,
          onPressed: _verify,
        ),
      ],
      if (c.readyToActivate && !live) ...[
        const SizedBox(height: 16),
        GradientButton(
          label: 'ACTIVATE RECEPTIONIST',
          loading: _activating,
          onPressed: _activate,
        ),
      ],
      if (live) ...[
        const SizedBox(height: 8),
        Row(
          children: [
            const Icon(Icons.check_circle_rounded, color: LGColors.green, size: 18),
            const SizedBox(width: 8),
            Text('Live on your website', style: LGText.inter(size: 14, weight: FontWeight.w700)),
          ],
        ),
        const SizedBox(height: 10),
        if (c.siteUrl != null)
          OutlinedButton.icon(
            onPressed: () => launchUrl(
              Uri.parse(c.siteUrl!),
              mode: LaunchMode.externalApplication,
            ),
            icon: const Icon(Icons.open_in_new_rounded),
            label: const Text('Open my website'),
          ),
      ],
      const SizedBox(height: 28),
      ExpansionTile(
        tilePadding: EdgeInsets.zero,
        title: Text(
          'Connection settings',
          style: LGText.inter(size: 13, weight: FontWeight.w600),
        ),
        children: [
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                onPressed: _disconnect,
                style: OutlinedButton.styleFrom(foregroundColor: LGColors.danger),
                icon: const Icon(Icons.link_off_rounded),
                label: const Text('Disconnect website'),
              ),
            ),
          ),
        ],
      ),
    ];
  }

  Widget _snippetCard(String snippet) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: LGColors.surfaceAlt,
        borderRadius: BorderRadius.circular(14),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Give this to your website administrator',
            style: LGText.inter(size: 12, weight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          SelectableText(
            snippet,
            style: LGText.inter(size: 11.5).copyWith(fontFamily: 'monospace'),
          ),
          const SizedBox(height: 10),
          OutlinedButton.icon(
            onPressed: () {
              Clipboard.setData(ClipboardData(text: snippet));
              ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(content: Text('Copied to clipboard.')),
              );
            },
            icon: const Icon(Icons.copy_rounded, size: 16),
            label: const Text('Copy installation instructions'),
          ),
        ],
      ),
    );
  }
}

class _StatusSteps extends StatelessWidget {
  final String state;
  final bool verified;
  final bool live;
  const _StatusSteps({required this.state, required this.verified, required this.live});

  @override
  Widget build(BuildContext context) {
    final steps = [
      ('Connecting', state != 'NOT_CONNECTED'),
      ('Verified', verified),
      ('Live', live),
    ];
    return Row(
      children: [
        for (var i = 0; i < steps.length; i++) ...[
          Column(
            children: [
              Icon(
                steps[i].$2 ? Icons.check_circle_rounded : Icons.radio_button_unchecked,
                color: steps[i].$2 ? LGColors.cyan : LGColors.textMuted,
                size: 20,
              ),
              const SizedBox(height: 4),
              Text(steps[i].$1, style: LGText.inter(size: 10, color: LGColors.textMuted)),
            ],
          ),
          if (i < steps.length - 1)
            Expanded(
              child: Container(
                height: 2,
                margin: const EdgeInsets.only(bottom: 16),
                color: steps[i + 1].$2 ? LGColors.cyan : LGColors.border,
              ),
            ),
        ],
      ],
    );
  }
}
