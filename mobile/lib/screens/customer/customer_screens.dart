// Customer mode (Phase 5, docs/CUSTOMER_EXPERIENCE.md §12): a customer of a
// business that uses LeadGenius opens its page, browses what it offers, sends
// an enquiry or request and follows it up - with no LeadGenius account.
//
// These screens live in their own navigator branch and only use CustomerApi
// (/api/public/ + X-Customer-Token). Nothing here imports or links to the
// workspace (HomeShell, DashboardApi), so a customer cannot reach business
// screens.
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../services/customer_api.dart';
import '../../theme.dart';
import 'restaurant_customer.dart';

Color brandColor(Object? hex, [Color fallback = const Color(0xFF0E7490)]) {
  final text = '$hex';
  if (!RegExp(r'^#[0-9a-fA-F]{6}$').hasMatch(text)) return fallback;
  return Color(int.parse('FF${text.substring(1)}', radix: 16));
}

ThemeData customerTheme(Color primary) => ThemeData(
  useMaterial3: true,
  colorScheme: ColorScheme.fromSeed(seedColor: primary, primary: primary),
  inputDecorationTheme: const InputDecorationTheme(border: OutlineInputBorder()),
);

String _when(Object? iso) {
  final d = DateTime.tryParse('$iso')?.toLocal();
  if (d == null) return '';
  String two(int n) => n.toString().padLeft(2, '0');
  return '${d.year}-${two(d.month)}-${two(d.day)} ${two(d.hour)}:${two(d.minute)}';
}

String _idempotencyKey() {
  final r = Random.secure();
  return List.generate(24, (_) => 'abcdefghijklmnopqrstuvwxyz0123456789'[r.nextInt(36)]).join();
}

String priceText(Map item) {
  final price = '${item['price'] ?? ''}';
  if (price.isEmpty) return '';
  final max = '${item['price_max'] ?? ''}';
  final currency = '${item['currency'] ?? ''}';
  return [if (currency.isNotEmpty) currency, max.isNotEmpty ? '$price – $max' : price].join(' ');
}

Widget _errorView(String text, {VoidCallback? retry}) => Padding(
  padding: const EdgeInsets.all(24),
  child: Column(
    mainAxisSize: MainAxisSize.min,
    children: [
      Text(text, textAlign: TextAlign.center),
      if (retry != null) ...[const SizedBox(height: 12), OutlinedButton(onPressed: retry, child: const Text('Try again'))],
    ],
  ),
);

// ── entry: open a business by its page address ─────────────────────────

class CustomerEntryScreen extends StatefulWidget {
  const CustomerEntryScreen({super.key, this.api});
  final CustomerApi? api;
  @override
  State<CustomerEntryScreen> createState() => _CustomerEntryScreenState();
}

class _CustomerEntryScreenState extends State<CustomerEntryScreen> {
  late final CustomerApi _api = widget.api ?? CustomerApi();
  final _address = TextEditingController();
  List<Map<String, String>> _recent = [];
  String? _error;

  @override
  void initState() {
    super.initState();
    _api.store.recent().then((r) => mounted ? setState(() => _recent = r) : null);
  }

  @override
  void dispose() {
    _address.dispose();
    super.dispose();
  }

  void _open([String? slug]) {
    final value = slug ?? parseBusinessSlug(_address.text);
    if (value == null) {
      setState(() => _error = 'Enter the page address the business gave you, for example "my-bakery" or a link ending in /b/my-bakery/.');
      return;
    }
    setState(() => _error = null);
    Navigator.of(context)
        .push(
          MaterialPageRoute(
            builder: (_) => BusinessPageScreen(slug: value, api: _api),
          ),
        )
        .then((_) => _api.store.recent().then((r) => mounted ? setState(() => _recent = r) : null));
  }

  // LeadGenius's own entry page: the app's dark brand. Each business's page
  // (below) then uses that business's colours, like the public web page.
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Find a business')),
    body: SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 24),
        children: [
          const LGEmptyState(
            icon: Icons.storefront_rounded,
            title: 'Open a business page',
            subtitle: 'Browse, ask and book. No account needed.',
          ),
          TextField(
            key: const Key('cx-address'),
            controller: _address,
            decoration: InputDecoration(
              labelText: 'Page address or link',
              hintText: 'my-bakery',
              prefixIcon: const Icon(Icons.link_rounded),
              errorText: _error,
              errorMaxLines: 3,
            ),
            autocorrect: false,
            textInputAction: TextInputAction.go,
            onSubmitted: (_) => _open(),
          ),
          const SizedBox(height: 14),
          SizedBox(width: double.infinity, child: GradientButton(label: 'OPEN PAGE', onPressed: () => _open())),
          if (_recent.isNotEmpty) ...[
            const SizedBox(height: 28),
            const LGSectionLabel('RECENTLY OPENED'),
            const SizedBox(height: 8),
            for (final r in _recent)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Material(
                  color: LGColors.surface,
                  borderRadius: BorderRadius.circular(14),
                  child: ListTile(
                    leading: const Icon(Icons.storefront_outlined, color: LGColors.cyan),
                    title: Text(r['name']!.isEmpty ? r['slug']! : r['name']!),
                    subtitle: Text('/b/${r['slug']}/'),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => _open(r['slug']),
                  ),
                ),
              ),
          ],
        ],
      ),
    ),
  );
}

// ── a business's page ──────────────────────────────────────────────────

class BusinessPageScreen extends StatefulWidget {
  const BusinessPageScreen({super.key, required this.slug, required this.api, this.initialTab = 0});
  final String slug;
  final CustomerApi api;
  final int initialTab;
  @override
  State<BusinessPageScreen> createState() => _BusinessPageScreenState();
}

class _BusinessPageScreenState extends State<BusinessPageScreen> {
  Map<String, dynamic>? _page;
  String? _error;
  late int _tab = widget.initialTab;
  final _mineKey = GlobalKey<_MineTabState>();

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final page = await widget.api.page(widget.slug);
      if (!mounted) return;
      setState(() => _page = page);
      widget.api.store.remember(widget.slug, '${page['name']}');
    } on CustomerApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  void _goTo(int tab) {
    setState(() => _tab = tab);
    if (tab == 3) _mineKey.currentState?.load();
  }

  @override
  Widget build(BuildContext context) {
    final page = _page;
    if (page == null) {
      return Theme(
        data: customerTheme(const Color(0xFF0E7490)),
        child: Scaffold(
          appBar: AppBar(),
          body: Center(child: _error != null ? _errorView(_error!, retry: _load) : const CircularProgressIndicator()),
        ),
      );
    }
    final b = Map<String, dynamic>.from(page['branding'] ?? {});
    final offers = Map<String, dynamic>.from(page['offers'] ?? {});
    final canContact = (page['forms'] as List? ?? []).isNotEmpty;
    final tabs = [
      _HomeTab(
        page: page,
        api: widget.api,
        onContact: canContact ? () => _goTo(2) : null,
        restaurant: offers['restaurant'] == true ? RestaurantHomeCard(slug: widget.slug, api: widget.api, onMine: () => _goTo(3)) : null,
      ),
      _CatalogueTab(slug: widget.slug, api: widget.api, page: page, onAsk: _askAbout),
      _ContactTab(slug: widget.slug, api: widget.api, page: page, onSent: () => _goTo(3)),
      _MineTab(key: _mineKey, slug: widget.slug, api: widget.api, page: page),
    ];
    return Theme(
      data: customerTheme(brandColor(b['primary_color'])),
      child: Builder(
        builder: (context) => Scaffold(
          appBar: AppBar(
            title: Text('${page['name']}', overflow: TextOverflow.ellipsis),
            actions: [
              if (offers['chat'] == true)
                IconButton(
                  tooltip: 'Chat on the web page',
                  icon: const Icon(Icons.chat_bubble_outline),
                  onPressed: () => launchUrl(Uri.parse('${widget.api.base}/b/${widget.slug}/'), mode: LaunchMode.externalApplication),
                ),
            ],
          ),
          body: SafeArea(
            child: IndexedStack(index: _tab, children: tabs),
          ),
          bottomNavigationBar: NavigationBar(
            selectedIndex: _tab,
            onDestinationSelected: _goTo,
            destinations: const [
              NavigationDestination(icon: Icon(Icons.storefront_outlined), label: 'About'),
              NavigationDestination(icon: Icon(Icons.sell_outlined), label: 'Catalogue'),
              NavigationDestination(icon: Icon(Icons.edit_note), label: 'Contact'),
              NavigationDestination(icon: Icon(Icons.receipt_long_outlined), label: 'My requests'),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _askAbout(Map item) async {
    final forms = (_page!['forms'] as List? ?? []).where((f) => f['uses_item'] == true).toList();
    if (forms.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('This business is not taking enquiries about items here.')));
      return;
    }
    final sent = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => Theme(
          data: Theme.of(context),
          child: RequestFormScreen(
            slug: widget.slug,
            api: widget.api,
            page: _page!,
            form: Map<String, dynamic>.from(forms.first),
            item: item,
          ),
        ),
      ),
    );
    if (sent == true) _goTo(3);
  }
}

class _HomeTab extends StatelessWidget {
  const _HomeTab({required this.page, required this.api, this.onContact, this.restaurant});
  final Map<String, dynamic> page;
  final CustomerApi api;
  final VoidCallback? onContact;
  final Widget? restaurant;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final b = Map<String, dynamic>.from(page['branding'] ?? {});
    final contact = Map<String, dynamic>.from(page['contact'] ?? {});
    final hours = page['hours'] as Map?;
    final cover = api.imageUrl(b['cover']);
    final logo = api.imageUrl(b['logo']);
    return ListView(
      padding: EdgeInsets.zero,
      children: [
        if (cover.isNotEmpty)
          AspectRatio(
            aspectRatio: 3,
            child: Image.network(cover, fit: BoxFit.cover, errorBuilder: (_, _, _) => const SizedBox()),
          ),
        Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  if (logo.isNotEmpty) ...[
                    ClipRRect(
                      borderRadius: BorderRadius.circular(12),
                      child: Image.network(logo, width: 56, height: 56, fit: BoxFit.cover, errorBuilder: (_, _, _) => const SizedBox()),
                    ),
                    const SizedBox(width: 12),
                  ],
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('${page['name']}', style: theme.textTheme.headlineSmall),
                        if ('${page['tagline'] ?? ''}'.isNotEmpty) Text('${page['tagline']}', style: theme.textTheme.bodyMedium),
                      ],
                    ),
                  ),
                ],
              ),
              if ('${page['welcome_message'] ?? ''}'.isNotEmpty) ...[const SizedBox(height: 12), Text('${page['welcome_message']}')],
              if ('${page['about'] ?? ''}'.isNotEmpty) ...[const SizedBox(height: 12), Text('${page['about']}')],
              ?restaurant,
              if (onContact != null) ...[
                const SizedBox(height: 16),
                FilledButton.icon(onPressed: onContact, icon: const Icon(Icons.edit_note), label: const Text('Send an enquiry or request')),
              ],
              if (hours != null) ...[
                const SizedBox(height: 24),
                Text('Opening hours', style: theme.textTheme.titleMedium),
                if (hours['open_now'] != null)
                  Text(
                    hours['open_now'] == true ? 'Open now' : 'Closed now',
                    style: TextStyle(color: hours['open_now'] == true ? Colors.green.shade700 : theme.colorScheme.error),
                  ),
                for (final e in Map<String, dynamic>.from(hours['days'] ?? {}).entries)
                  Text(
                    '${e.key[0].toUpperCase()}${e.key.substring(1)}: ${(e.value as List).isEmpty ? 'Closed' : (e.value as List).map((r) => r is List ? r.join('–') : '$r').join(', ')}',
                  ),
                if ('${hours['note'] ?? ''}'.isNotEmpty) Text('${hours['note']}'),
              ],
              for (final loc in (page['locations'] as List? ?? [])) ...[
                const SizedBox(height: 16),
                Text('${loc['name']}', style: theme.textTheme.titleSmall),
                Text([loc['address'], loc['city'], loc['country']].where((x) => '${x ?? ''}'.isNotEmpty).join(', ')),
              ],
              for (final info in (page['info'] as List? ?? [])) ...[
                const SizedBox(height: 16),
                Text('${info['title']}', style: theme.textTheme.titleSmall),
                if ('${info['body'] ?? ''}'.isNotEmpty) Text('${info['body']}'),
              ],
              const SizedBox(height: 24),
              Text('Contact', style: theme.textTheme.titleMedium),
              if ('${contact['phone'] ?? ''}'.isNotEmpty)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.phone_outlined),
                  title: Text('${contact['phone']}'),
                  onTap: () => launchUrl(Uri(scheme: 'tel', path: '${contact['phone']}')),
                ),
              if ('${contact['email'] ?? ''}'.isNotEmpty)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.email_outlined),
                  title: Text('${contact['email']}'),
                  onTap: () => launchUrl(Uri(scheme: 'mailto', path: '${contact['email']}')),
                ),
              if ('${contact['website'] ?? ''}'.isNotEmpty)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.language),
                  title: Text('${contact['website']}'),
                  onTap: () => launchUrl(Uri.parse('${contact['website']}'), mode: LaunchMode.externalApplication),
                ),
              for (final s in Map<String, dynamic>.from(contact['social'] ?? {}).entries)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.link),
                  title: Text('${s.key[0].toUpperCase()}${s.key.substring(1)}'),
                  onTap: () => launchUrl(Uri.parse('${s.value}'), mode: LaunchMode.externalApplication),
                ),
            ],
          ),
        ),
      ],
    );
  }
}

// ── catalogue ──────────────────────────────────────────────────────────

class _CatalogueTab extends StatefulWidget {
  const _CatalogueTab({required this.slug, required this.api, required this.page, required this.onAsk});
  final String slug;
  final CustomerApi api;
  final Map<String, dynamic> page;
  final void Function(Map item) onAsk;
  @override
  State<_CatalogueTab> createState() => _CatalogueTabState();
}

class _CatalogueTabState extends State<_CatalogueTab> {
  final _q = TextEditingController();
  String _kind = '';
  String _category = '';
  List<Map<String, dynamic>> _items = [];
  int? _next;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  Future<void> _load({int offset = 0}) async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = await widget.api.catalogue(widget.slug, kind: _kind, category: _category, q: _q.text.trim(), offset: offset);
      if (!mounted) return;
      setState(() {
        final rows = [for (final r in (res['results'] as List)) Map<String, dynamic>.from(r)];
        _items = offset == 0 ? rows : [..._items, ...rows];
        _next = res['next_offset'] as int?;
      });
    } on CustomerApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final cat = Map<String, dynamic>.from(widget.page['catalogue'] ?? {});
    final categories = [for (final c in (cat['categories'] as List? ?? [])) '$c'];
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        TextField(
          controller: _q,
          decoration: InputDecoration(
            labelText: 'Search',
            suffixIcon: IconButton(tooltip: 'Search', icon: const Icon(Icons.search), onPressed: _load),
          ),
          textInputAction: TextInputAction.search,
          onSubmitted: (_) => _load(),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            for (final k in const [
              ['', 'All'],
              ['PRODUCT', 'Products'],
              ['SERVICE', 'Services'],
            ])
              ChoiceChip(
                label: Text(k[1]),
                selected: _kind == k[0],
                onSelected: (_) {
                  setState(() => _kind = k[0]);
                  _load();
                },
              ),
            for (final c in categories)
              FilterChip(
                label: Text(c),
                selected: _category == c,
                onSelected: (on) {
                  setState(() => _category = on ? c : '');
                  _load();
                },
              ),
          ],
        ),
        if (_error != null) _errorView(_error!, retry: _load),
        if (!_loading && _error == null && _items.isEmpty)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Text('Nothing to show here yet.', textAlign: TextAlign.center),
          ),
        for (final item in _items)
          Card(
            margin: const EdgeInsets.only(top: 12),
            clipBehavior: Clip.antiAlias,
            child: InkWell(
              onTap: () => Navigator.of(context).push(
                MaterialPageRoute(
                  builder: (_) => Theme(
                    data: Theme.of(context),
                    child: ItemScreen(api: widget.api, item: item, onAsk: widget.onAsk),
                  ),
                ),
              ),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    if ((item['images'] as List? ?? []).isNotEmpty) ...[
                      ClipRRect(
                        borderRadius: BorderRadius.circular(8),
                        child: Image.network(
                          widget.api.imageUrl((item['images'] as List).first),
                          width: 72,
                          height: 72,
                          fit: BoxFit.cover,
                          errorBuilder: (_, _, _) => const SizedBox(width: 72, height: 72),
                        ),
                      ),
                      const SizedBox(width: 12),
                    ],
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('${item['title']}', style: Theme.of(context).textTheme.titleSmall),
                          if (priceText(item).isNotEmpty) Text(priceText(item)),
                          if ('${item['availability'] ?? ''}'.isNotEmpty)
                            Text('${item['availability']}', style: Theme.of(context).textTheme.bodySmall),
                          if ('${item['description'] ?? ''}'.isNotEmpty)
                            Text(
                              '${item['description']}',
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: Theme.of(context).textTheme.bodySmall,
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        if (_loading)
          const Padding(
            padding: EdgeInsets.all(24),
            child: Center(child: CircularProgressIndicator()),
          ),
        if (!_loading && _next != null)
          TextButton(
            onPressed: () => _load(offset: _next!),
            child: const Text('Show more'),
          ),
      ],
    );
  }
}

class ItemScreen extends StatelessWidget {
  const ItemScreen({super.key, required this.api, required this.item, required this.onAsk});
  final CustomerApi api;
  final Map item;
  final void Function(Map item) onAsk;

  @override
  Widget build(BuildContext context) {
    final images = item['images'] as List? ?? [];
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: Text('${item['title']}', overflow: TextOverflow.ellipsis)),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            if (images.isNotEmpty)
              SizedBox(
                height: 220,
                child: PageView(
                  children: [
                    for (final img in images)
                      Semantics(
                        label: '${img['alt_text'] ?? item['title']}',
                        image: true,
                        child: Image.network(api.imageUrl(img), fit: BoxFit.contain, errorBuilder: (_, _, _) => const SizedBox()),
                      ),
                  ],
                ),
              ),
            const SizedBox(height: 12),
            Text('${item['title']}', style: theme.textTheme.headlineSmall),
            if (priceText(item).isNotEmpty) Text(priceText(item), style: theme.textTheme.titleMedium),
            if ('${item['price_note'] ?? ''}'.isNotEmpty) Text('${item['price_note']}', style: theme.textTheme.bodySmall),
            if ('${item['availability'] ?? ''}'.isNotEmpty) Text('Availability: ${item['availability']}'),
            if ('${item['duration'] ?? ''}'.isNotEmpty) Text('Duration: ${item['duration']}'),
            if ('${item['description'] ?? ''}'.isNotEmpty) ...[const SizedBox(height: 12), Text('${item['description']}')],
            if ((item['variants'] as List? ?? []).isNotEmpty) ...[
              const SizedBox(height: 16),
              Text('Options', style: theme.textTheme.titleSmall),
              for (final v in item['variants'] as List) Text('${v['name']}${'${v['price'] ?? ''}'.isNotEmpty ? ': ${v['price']}' : ''}'),
            ],
            if ((item['specs'] as List? ?? []).isNotEmpty) ...[
              const SizedBox(height: 16),
              Text('Details', style: theme.textTheme.titleSmall),
              for (final s in item['specs'] as List) Text('${s['name']}: ${s['value']}'),
            ],
            const SizedBox(height: 20),
            FilledButton.icon(
              onPressed: () {
                Navigator.of(context).pop();
                onAsk(item);
              },
              icon: const Icon(Icons.help_outline),
              label: const Text('Ask about this'),
            ),
          ],
        ),
      ),
    );
  }
}

// ── contact: choose a form, fill it in ─────────────────────────────────

class _ContactTab extends StatelessWidget {
  const _ContactTab({required this.slug, required this.api, required this.page, required this.onSent});
  final String slug;
  final CustomerApi api;
  final Map<String, dynamic> page;
  final VoidCallback onSent;

  @override
  Widget build(BuildContext context) {
    final forms = page['forms'] as List? ?? [];
    if (forms.isEmpty) {
      return _errorView(
        '${page['name']} is not taking enquiries or requests here at the moment. Use the contact details on the About tab.',
      );
    }
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('What would you like to do?'),
        for (final f in forms)
          Card(
            margin: const EdgeInsets.only(top: 12),
            child: ListTile(
              title: Text('${f['name']}'),
              subtitle: Text('${f['description']}'),
              trailing: const Icon(Icons.chevron_right),
              onTap: () async {
                final sent = await Navigator.of(context).push<bool>(
                  MaterialPageRoute(
                    builder: (_) => Theme(
                      data: Theme.of(context),
                      child: RequestFormScreen(slug: slug, api: api, page: page, form: Map<String, dynamic>.from(f)),
                    ),
                  ),
                );
                if (sent == true) onSent();
              },
            ),
          ),
      ],
    );
  }
}

class RequestFormScreen extends StatefulWidget {
  const RequestFormScreen({super.key, required this.slug, required this.api, required this.page, required this.form, this.item});
  final String slug;
  final CustomerApi api;
  final Map<String, dynamic> page;
  final Map<String, dynamic> form;
  final Map? item;
  @override
  State<RequestFormScreen> createState() => _RequestFormScreenState();
}

class _RequestFormScreenState extends State<RequestFormScreen> {
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _phone = TextEditingController();
  final _message = TextEditingController();
  final _time = TextEditingController();
  final _party = TextEditingController();
  final Map<String, TextEditingController> _text = {};
  final Map<String, String> _choice = {};
  final String _key = _idempotencyKey(); // one per form: a retried send never makes a duplicate
  DateTime? _date;
  String _category = '';
  String _contact = '';
  bool _agree = false;
  bool _marketing = false;
  bool _busy = false;
  String? _message_;
  Map<String, String> _fields = {};

  List<Map<String, dynamic>> get _formFields => [for (final f in (widget.form['fields'] as List? ?? [])) Map<String, dynamic>.from(f)];

  @override
  void initState() {
    super.initState();
    for (final f in _formFields) {
      if (f['type'] == 'choice') {
        _choice[f['id']] = '';
      } else {
        _text[f['id']] = TextEditingController();
      }
    }
    if (widget.item != null) _message.text = 'About ${widget.item!['title']}: ';
  }

  @override
  void dispose() {
    for (final c in [_name, _email, _phone, _message, _time, _party, ..._text.values]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _send() async {
    setState(() {
      _busy = true;
      _message_ = null;
      _fields = {};
    });
    final data = <String, dynamic>{
      'template': widget.form['id'],
      'name': _name.text.trim(),
      'email': _email.text.trim(),
      'phone': _phone.text.trim(),
      'message': _message.text.trim(),
      'preferred_contact': _contact,
      'agree': _agree,
      'marketing_consent': _marketing,
      'idempotency_key': _key,
      'fields': {
        for (final e in _text.entries)
          if (e.value.text.trim().isNotEmpty) e.key: e.value.text.trim(),
        for (final e in _choice.entries)
          if (e.value.isNotEmpty) e.key: e.value,
      },
      if (_category.isNotEmpty) 'category': _category,
      if (widget.item != null) 'item': widget.item!['id'],
      if (widget.form['uses_date'] == true && _date != null)
        'preferred_date': '${_date!.year}-${_date!.month.toString().padLeft(2, '0')}-${_date!.day.toString().padLeft(2, '0')}',
      if (widget.form['uses_date'] == true && _time.text.trim().isNotEmpty) 'preferred_time': _time.text.trim(),
      if (widget.form['uses_party'] == true && int.tryParse(_party.text.trim()) != null) 'party_size': int.parse(_party.text.trim()),
    };
    try {
      final res = await widget.api.submit(widget.slug, data);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          title: Text('Reference ${res['request']?['reference'] ?? ''}'),
          content: Text('${res['message']}'),
          actions: [TextButton(onPressed: () => Navigator.of(dialogContext).pop(), child: const Text('OK'))],
        ),
      );
      if (mounted) Navigator.of(context).pop(true);
    } on CustomerApiException catch (e) {
      if (mounted) {
        setState(() {
          _message_ = e.message;
          _fields = e.fields;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String? _err(String key) => _fields[key];

  @override
  Widget build(BuildContext context) {
    final f = widget.form;
    final categories = [for (final c in (widget.page['enquiry_categories'] as List? ?? [])) '$c'];
    final booking = f['kind'] != 'ENQUIRY';
    Widget gap() => const SizedBox(height: 12);
    return Scaffold(
      appBar: AppBar(title: Text('${f['name']}')),
      body: SafeArea(
        child: AbsorbPointer(
          absorbing: _busy,
          child: ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Text('${f['description']}'),
              if (booking) ...[
                gap(),
                Text(
                  'This is a request. ${widget.page['name']} will accept or decline it - it is not confirmed until they do.',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
              if (widget.item != null) ...[gap(), Chip(label: Text('${widget.item!['title']}'))],
              if (_message_ != null) ...[gap(), Text(_message_!, style: TextStyle(color: Theme.of(context).colorScheme.error))],
              gap(),
              TextField(
                key: const Key('cx-name'),
                controller: _name,
                decoration: InputDecoration(labelText: 'Your name', errorText: _err('name')),
                autofillHints: const [AutofillHints.name],
              ),
              gap(),
              TextField(
                key: const Key('cx-email'),
                controller: _email,
                keyboardType: TextInputType.emailAddress,
                decoration: InputDecoration(labelText: 'Email', errorText: _err('email'), errorMaxLines: 2),
                autofillHints: const [AutofillHints.email],
              ),
              gap(),
              TextField(
                controller: _phone,
                keyboardType: TextInputType.phone,
                decoration: InputDecoration(labelText: 'Phone (optional)', errorText: _err('phone'), errorMaxLines: 2),
                autofillHints: const [AutofillHints.telephoneNumber],
              ),
              gap(),
              DropdownButtonFormField<String>(
                initialValue: _contact,
                decoration: InputDecoration(labelText: 'How should they reply?', errorText: _err('preferred_contact'), errorMaxLines: 2),
                items: const [
                  DropdownMenuItem(value: '', child: Text('Any way')),
                  DropdownMenuItem(value: 'EMAIL', child: Text('Email')),
                  DropdownMenuItem(value: 'PHONE', child: Text('Phone call')),
                  DropdownMenuItem(value: 'SMS', child: Text('SMS')),
                  DropdownMenuItem(value: 'WHATSAPP', child: Text('WhatsApp')),
                ],
                onChanged: (v) => setState(() => _contact = v ?? ''),
              ),
              if (categories.isNotEmpty && f['kind'] == 'ENQUIRY') ...[
                gap(),
                DropdownButtonFormField<String>(
                  initialValue: _category,
                  decoration: InputDecoration(labelText: 'Topic', errorText: _err('category')),
                  items: [
                    const DropdownMenuItem(value: '', child: Text('Choose a topic')),
                    for (final c in categories) DropdownMenuItem(value: c, child: Text(c)),
                  ],
                  onChanged: (v) => setState(() => _category = v ?? ''),
                ),
              ],
              if (f['uses_date'] == true) ...[
                gap(),
                OutlinedButton.icon(
                  key: const Key('cx-date'),
                  icon: const Icon(Icons.event),
                  label: Text(
                    _date == null
                        ? 'Preferred date'
                        : '${_date!.year}-${_date!.month.toString().padLeft(2, '0')}-${_date!.day.toString().padLeft(2, '0')}',
                  ),
                  onPressed: () async {
                    final now = DateTime.now();
                    final picked = await showDatePicker(
                      context: context,
                      firstDate: now,
                      lastDate: now.add(const Duration(days: 365)),
                      initialDate: _date ?? now,
                    );
                    if (picked != null) setState(() => _date = picked);
                  },
                ),
                if (_err('preferred_date') != null)
                  Text(_err('preferred_date')!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
                gap(),
                TextField(
                  controller: _time,
                  keyboardType: TextInputType.datetime,
                  decoration: InputDecoration(labelText: 'Preferred time (HH:MM)', errorText: _err('preferred_time')),
                ),
              ],
              if (f['uses_party'] == true) ...[
                gap(),
                TextField(
                  controller: _party,
                  keyboardType: TextInputType.number,
                  decoration: InputDecoration(labelText: 'Number of people', errorText: _err('party_size')),
                ),
              ],
              for (final field in _formFields) ...[
                gap(),
                if (field['type'] == 'choice')
                  DropdownButtonFormField<String>(
                    initialValue: _choice[field['id']],
                    isExpanded: true,
                    decoration: InputDecoration(labelText: '${field['label']}', errorText: _err('fields.${field['id']}')),
                    items: [
                      if (!(field['choices'] as List).any((c) => c['value'] == ''))
                        const DropdownMenuItem(value: '', child: Text('Choose')),
                      for (final c in field['choices'] as List) DropdownMenuItem(value: '${c['value']}', child: Text('${c['label']}')),
                    ],
                    onChanged: (v) => setState(() => _choice[field['id']] = v ?? ''),
                  )
                else
                  TextField(
                    controller: _text[field['id']],
                    maxLines: field['type'] == 'longtext' ? 4 : 1,
                    keyboardType: ['int', 'money'].contains(field['type']) ? const TextInputType.numberWithOptions(decimal: true) : null,
                    decoration: InputDecoration(
                      labelText: '${field['label']}',
                      helperText: '${field['help'] ?? ''}'.isEmpty ? null : '${field['help']}',
                      errorText: _err('fields.${field['id']}'),
                      errorMaxLines: 2,
                    ),
                  ),
              ],
              gap(),
              TextField(
                key: const Key('cx-message'),
                controller: _message,
                maxLines: 5,
                decoration: InputDecoration(
                  labelText: f['id'] == 'general' ? 'Your message' : 'Anything else (optional)',
                  errorText: _err('message'),
                ),
              ),
              gap(),
              CheckboxListTile(
                key: const Key('cx-agree'),
                contentPadding: EdgeInsets.zero,
                value: _agree,
                onChanged: (v) => setState(() => _agree = v ?? false),
                title: Text('${widget.page['name']} may use these details to reply to me about this.'),
                subtitle: _err('agree') != null ? Text(_err('agree')!, style: TextStyle(color: Theme.of(context).colorScheme.error)) : null,
              ),
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: _marketing,
                onChanged: (v) => setState(() => _marketing = v ?? false),
                title: const Text('Also send me offers and news (optional)'),
              ),
              gap(),
              FilledButton(key: const Key('cx-send'), onPressed: _busy ? null : _send, child: Text(_busy ? 'Sending…' : 'Send')),
            ],
          ),
        ),
      ),
    );
  }
}

// ── my requests: the portal ────────────────────────────────────────────

class _MineTab extends StatefulWidget {
  const _MineTab({super.key, required this.slug, required this.api, required this.page});
  final String slug;
  final CustomerApi api;
  final Map<String, dynamic> page;
  @override
  State<_MineTab> createState() => _MineTabState();
}

class _MineTabState extends State<_MineTab> {
  Map<String, dynamic>? _data;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await widget.api.portal(widget.slug);
      if (mounted) setState(() => _data = data);
    } on CustomerApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _signIn() async {
    final ok = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (_) => Theme(
        data: Theme.of(context),
        child: _SignInSheet(slug: widget.slug, api: widget.api),
      ),
    );
    if (ok == true) load();
  }

  Future<void> _signOut() async {
    await widget.api.signOut(widget.slug);
    load();
  }

  @override
  Widget build(BuildContext context) {
    final offers = Map<String, dynamic>.from(widget.page['offers'] ?? {});
    final theme = Theme.of(context);
    if (_loading && _data == null) return const Center(child: CircularProgressIndicator());
    if (_error != null) return _errorView(_error!, retry: load);
    final data = _data;
    final portal = data?['scope'] == 'PORTAL';
    return RefreshIndicator(
      onRefresh: load,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (!portal) ...[
            Text(data == null ? 'Nothing here yet' : 'Requests sent from this device', style: theme.textTheme.titleMedium),
            const SizedBox(height: 4),
            Text(
              offers['portal_sign_in'] == true
                  ? 'Sign in with the email address or phone number you gave ${widget.page['name']} to see everything you have sent them.'
                  : 'Requests you send from this device appear here. ${offers['portal'] == true ? 'Signing in with a code is not available for this business yet.' : ''}',
            ),
            if (offers['portal_sign_in'] == true) ...[
              const SizedBox(height: 8),
              FilledButton.tonal(key: const Key('cx-sign-in'), onPressed: _signIn, child: const Text('Sign in with a code')),
            ],
          ] else ...[
            Row(
              children: [
                Expanded(
                  child: Text(
                    'Signed in${data?['customer']?['name'] != null ? ' as ${data!['customer']['name']}' : ''}',
                    style: theme.textTheme.titleMedium,
                  ),
                ),
                TextButton(onPressed: _signOut, child: const Text('Sign out')),
              ],
            ),
          ],
          if (data != null) ...[
            RestaurantPortalSection(slug: widget.slug, api: widget.api, data: data, onChanged: load),
            const SizedBox(height: 16),
            Text('Requests', style: theme.textTheme.titleMedium),
            if ((data['requests'] as List).isEmpty) const Text('None yet.'),
            for (final r in data['requests'] as List)
              Card(
                margin: const EdgeInsets.only(top: 8),
                child: ListTile(
                  title: Text('${r['kind_label']} · ${r['reference']}'),
                  subtitle: Text('${r['status_label']}\n${_when(r['created_at'])}'),
                  isThreeLine: true,
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => Navigator.of(context)
                      .push(
                        MaterialPageRoute(
                          builder: (_) => Theme(
                            data: theme,
                            child: CustomerRequestScreen(
                              slug: widget.slug,
                              api: widget.api,
                              token: '${r['_token']}',
                              reference: '${r['reference']}',
                            ),
                          ),
                        ),
                      )
                      .then((_) => load()),
                ),
              ),
            const SizedBox(height: 16),
            Text('Conversations', style: theme.textTheme.titleMedium),
            if ((data['conversations'] as List).isEmpty) const Text('None yet.'),
            for (final c in data['conversations'] as List)
              Card(
                margin: const EdgeInsets.only(top: 8),
                child: ListTile(
                  title: Text('${c['subject']} · ${c['channel']}'),
                  subtitle: Text('${c['last_message']}', maxLines: 2, overflow: TextOverflow.ellipsis),
                  trailing: const Icon(Icons.chevron_right),
                  onTap: () => Navigator.of(context)
                      .push(
                        MaterialPageRoute(
                          builder: (_) => Theme(
                            data: theme,
                            child: CustomerConversationScreen(
                              slug: widget.slug,
                              api: widget.api,
                              token: '${c['_token']}',
                              id: c['id'] as int,
                            ),
                          ),
                        ),
                      )
                      .then((_) => load()),
                ),
              ),
            if ((data['updates'] as List).isNotEmpty) ...[
              const SizedBox(height: 16),
              Text('Updates', style: theme.textTheme.titleMedium),
              for (final u in data['updates'] as List)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text('${u['title']}'),
                  subtitle: Text('${u['body'] ?? ''}\n${_when(u['at'] ?? u['created_at'])}'),
                  isThreeLine: true,
                ),
            ],
            if (portal) ...[
              const SizedBox(height: 16),
              OutlinedButton.icon(
                icon: const Icon(Icons.tune),
                label: const Text('Messages and privacy'),
                onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => Theme(
                      data: theme,
                      child: CustomerPreferencesScreen(slug: widget.slug, api: widget.api, customer: data['customer'] as Map?),
                    ),
                  ),
                ),
              ),
            ],
          ],
        ],
      ),
    );
  }
}

class _SignInSheet extends StatefulWidget {
  const _SignInSheet({required this.slug, required this.api});
  final String slug;
  final CustomerApi api;
  @override
  State<_SignInSheet> createState() => _SignInSheetState();
}

class _SignInSheetState extends State<_SignInSheet> {
  final _contact = TextEditingController();
  final _code = TextEditingController();
  String? _ticket;
  String? _info;
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _contact.dispose();
    _code.dispose();
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
    } on CustomerApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: EdgeInsets.fromLTRB(20, 20, 20, 20 + MediaQuery.of(context).viewInsets.bottom),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Sign in', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        if (_ticket == null) ...[
          TextField(
            key: const Key('cx-contact'),
            controller: _contact,
            decoration: const InputDecoration(labelText: 'Email or phone number'),
            keyboardType: TextInputType.emailAddress,
            autocorrect: false,
          ),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: _busy
                ? null
                : () => _run(() async {
                    final res = await widget.api.startSignIn(widget.slug, _contact.text.trim());
                    setState(() {
                      _ticket = '${res['ticket']}';
                      _info = '${res['message']}';
                    });
                  }),
            child: const Text('Send me a code'),
          ),
        ] else ...[
          Text(_info ?? ''),
          const SizedBox(height: 12),
          TextField(
            key: const Key('cx-code'),
            controller: _code,
            decoration: const InputDecoration(labelText: 'Code'),
            keyboardType: TextInputType.number,
          ),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: _busy
                ? null
                : () => _run(() async {
                    final navigator = Navigator.of(context);
                    await widget.api.confirmSignIn(widget.slug, _ticket!, _code.text.trim());
                    if (mounted) navigator.pop(true);
                  }),
            child: const Text('Sign in'),
          ),
        ],
        if (_error != null) ...[const SizedBox(height: 8), Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error))],
      ],
    ),
  );
}

class CustomerRequestScreen extends StatefulWidget {
  const CustomerRequestScreen({super.key, required this.slug, required this.api, required this.token, required this.reference});
  final String slug;
  final CustomerApi api;
  final String token;
  final String reference;
  @override
  State<CustomerRequestScreen> createState() => _CustomerRequestScreenState();
}

class _CustomerRequestScreenState extends State<CustomerRequestScreen> {
  Map<String, dynamic>? _r;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final r = await widget.api.request(widget.slug, widget.token, widget.reference);
      if (mounted) setState(() => _r = r);
    } on CustomerApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _cancel() async {
    final reason = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Cancel this request?'),
        content: TextField(
          controller: reason,
          decoration: const InputDecoration(labelText: 'Reason (optional)'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(dialogContext).pop(false), child: const Text('Keep it')),
          FilledButton(onPressed: () => Navigator.of(dialogContext).pop(true), child: const Text('Cancel request')),
        ],
      ),
    );
    final text = reason.text.trim();
    reason.dispose();
    if (ok != true) return;
    setState(() => _busy = true);
    try {
      final r = await widget.api.cancel(widget.slug, widget.token, widget.reference, text);
      if (mounted) setState(() => _r = r);
    } on CustomerApiException catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _r;
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: Text('Request ${widget.reference}')),
      body: SafeArea(
        child: r == null
            ? Center(child: _error != null ? _errorView(_error!, retry: _load) : const CircularProgressIndicator())
            : ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Text('${r['kind_label']}', style: theme.textTheme.titleLarge),
                  const SizedBox(height: 4),
                  Text('${r['status_label']}', style: theme.textTheme.titleMedium?.copyWith(color: theme.colorScheme.primary)),
                  if ('${r['item'] ?? ''}'.isNotEmpty) Text('About: ${r['item']}'),
                  if (r['preferred_date'] != null) Text('Preferred: ${r['preferred_date']} ${r['preferred_time'] ?? ''}'),
                  if (r['party_size'] != null) Text('People: ${r['party_size']}'),
                  if ('${r['message'] ?? ''}'.isNotEmpty) ...[const SizedBox(height: 8), Text('${r['message']}')],
                  if ('${r['response_note'] ?? ''}'.isNotEmpty) ...[
                    const SizedBox(height: 12),
                    Card(
                      child: Padding(padding: const EdgeInsets.all(12), child: Text('From the business: ${r['response_note']}')),
                    ),
                  ],
                  const SizedBox(height: 16),
                  Text('History', style: theme.textTheme.titleSmall),
                  for (final h in (r['history'] as List? ?? []))
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text('${h['status_label'] ?? ''}'.isNotEmpty ? '${h['status_label']}' : 'Note'),
                      subtitle: Text('${h['by']} · ${_when(h['at'])}${'${h['note'] ?? ''}'.isNotEmpty ? '\n${h['note']}' : ''}'),
                    ),
                  if (r['conversation'] != null)
                    OutlinedButton.icon(
                      icon: const Icon(Icons.forum_outlined),
                      label: const Text('Messages'),
                      onPressed: () => Navigator.of(context).push(
                        MaterialPageRoute(
                          builder: (_) => Theme(
                            data: theme,
                            child: CustomerConversationScreen(
                              slug: widget.slug,
                              api: widget.api,
                              token: widget.token,
                              id: r['conversation'] as int,
                            ),
                          ),
                        ),
                      ),
                    ),
                  if (r['can_cancel'] == true) ...[
                    const SizedBox(height: 8),
                    TextButton(onPressed: _busy ? null : _cancel, child: const Text('Cancel this request')),
                  ],
                ],
              ),
      ),
    );
  }
}

class CustomerConversationScreen extends StatefulWidget {
  const CustomerConversationScreen({super.key, required this.slug, required this.api, required this.token, required this.id});
  final String slug;
  final CustomerApi api;
  final String token;
  final int id;
  @override
  State<CustomerConversationScreen> createState() => _CustomerConversationScreenState();
}

class _CustomerConversationScreenState extends State<CustomerConversationScreen> {
  final _reply = TextEditingController();
  Map<String, dynamic>? _c;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _reply.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final c = await widget.api.conversation(widget.slug, widget.token, widget.id);
      if (mounted) setState(() => _c = c);
    } on CustomerApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _send() async {
    final text = _reply.text.trim();
    if (text.isEmpty) return;
    setState(() => _busy = true);
    try {
      final c = await widget.api.reply(widget.slug, widget.token, widget.id, text);
      _reply.clear();
      if (mounted) setState(() => _c = c);
    } on CustomerApiException catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = _c;
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(c == null ? 'Messages' : '${c['subject']}')),
      body: SafeArea(
        child: c == null
            ? Center(child: _error != null ? _errorView(_error!, retry: _load) : const CircularProgressIndicator())
            : Column(
                children: [
                  if ('${c['note'] ?? ''}'.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.all(8),
                      child: Text('${c['note']}', style: theme.textTheme.bodySmall),
                    ),
                  Expanded(
                    child: ListView(
                      padding: const EdgeInsets.all(12),
                      children: [
                        for (final m in c['messages'] as List)
                          Align(
                            alignment: m['from'] == 'customer' ? Alignment.centerRight : Alignment.centerLeft,
                            child: ConstrainedBox(
                              constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.8),
                              child: Card(
                                color: m['from'] == 'customer' ? theme.colorScheme.primaryContainer : null,
                                child: Padding(
                                  padding: const EdgeInsets.all(10),
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Text('${m['label']}', style: theme.textTheme.labelSmall),
                                      Text('${m['text']}'),
                                      for (final a in (m['attachments'] as List? ?? []))
                                        Text('📎 ${a['filename']} (${a['status']})', style: theme.textTheme.bodySmall),
                                      Text(_when(m['at']), style: theme.textTheme.labelSmall),
                                    ],
                                  ),
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ),
                  if (c['can_reply'] == true)
                    Padding(
                      padding: const EdgeInsets.all(8),
                      child: Row(
                        children: [
                          Expanded(
                            child: TextField(
                              key: const Key('cx-reply'),
                              controller: _reply,
                              minLines: 1,
                              maxLines: 4,
                              decoration: const InputDecoration(hintText: 'Write a message'),
                            ),
                          ),
                          IconButton(tooltip: 'Send', onPressed: _busy ? null : _send, icon: const Icon(Icons.send)),
                        ],
                      ),
                    )
                  else
                    Padding(padding: const EdgeInsets.all(12), child: Text('${c['reply_elsewhere']}')),
                ],
              ),
      ),
    );
  }
}

class CustomerPreferencesScreen extends StatefulWidget {
  const CustomerPreferencesScreen({super.key, required this.slug, required this.api, this.customer});
  final String slug;
  final CustomerApi api;
  final Map? customer;
  @override
  State<CustomerPreferencesScreen> createState() => _CustomerPreferencesScreenState();
}

class _CustomerPreferencesScreenState extends State<CustomerPreferencesScreen> {
  Map<String, dynamic>? _prefs;
  String? _error;
  static const _channels = [
    ['EMAIL', 'Email'],
    ['SMS', 'SMS'],
    ['WHATSAPP', 'WhatsApp'],
  ];

  @override
  void initState() {
    super.initState();
    widget.api.preferences(widget.slug).then((p) => mounted ? setState(() => _prefs = p) : null).catchError((Object e) {
      if (mounted) setState(() => _error = '$e');
      return null;
    });
  }

  Future<void> _set(String purpose, String channel, bool on) async {
    try {
      final p = await widget.api.setPreferences(widget.slug, {
        purpose: {channel: on},
      });
      if (mounted) setState(() => _prefs = p);
    } on CustomerApiException catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  Future<void> _privacy(String kind) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(kind == 'EXPORT' ? 'Ask for a copy of your data?' : 'Ask the business to delete your data?'),
        content: const Text('The business receives your request and is responsible for answering it.'),
        actions: [
          TextButton(onPressed: () => Navigator.of(dialogContext).pop(false), child: const Text('Not now')),
          FilledButton(onPressed: () => Navigator.of(dialogContext).pop(true), child: const Text('Send request')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      final message = await widget.api.privacyRequest(widget.slug, kind, '');
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
    } on CustomerApiException catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = _prefs;
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(title: const Text('Messages and privacy')),
      body: SafeArea(
        child: p == null
            ? Center(child: _error != null ? _errorView(_error!) : const CircularProgressIndicator())
            : ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  if (widget.customer != null) ...[
                    Text('Your details', style: theme.textTheme.titleMedium),
                    for (final c in (widget.customer!['contacts'] as List? ?? []))
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text('${c['value']}'),
                        subtitle: Text(c['verified'] == true ? 'Verified' : 'Not verified'),
                      ),
                    const SizedBox(height: 12),
                  ],
                  Text('${p['note']}'),
                  const SizedBox(height: 12),
                  Text('Updates about your requests', style: theme.textTheme.titleSmall),
                  for (final ch in _channels)
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text(ch[1]),
                      value: p['service']?[ch[0]] == true,
                      onChanged: (v) => _set('service', ch[0], v),
                    ),
                  Text('Offers and news', style: theme.textTheme.titleSmall),
                  for (final ch in _channels)
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text(ch[1]),
                      value: p['marketing']?[ch[0]] == true,
                      onChanged: (v) => _set('marketing', ch[0], v),
                    ),
                  const SizedBox(height: 16),
                  Text('Your data', style: theme.textTheme.titleSmall),
                  OutlinedButton(onPressed: () => _privacy('EXPORT'), child: const Text('Ask for a copy of my data')),
                  const SizedBox(height: 8),
                  OutlinedButton(onPressed: () => _privacy('ERASE'), child: const Text('Ask to delete my data')),
                ],
              ),
      ),
    );
  }
}
