// Customer page (web: Administration > Customer page, page id `customer_page`).
// The public page customers browse, ask questions and book from. Same tabs,
// fields, endpoints and wording as receptionist.html; the server decides who
// may change what (`can_manage`, `can_publish`).
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../services/api_client.dart';
import '../services/dashboard_api.dart';
import '../theme.dart';
import 'crm_common.dart';
import '../widgets/page_help.dart';

const _textFields = [
  ('display_name', 'Name on the page (blank uses your business name)', false),
  ('tagline', 'Tagline', false),
  ('public_phone', 'Public phone', false),
  ('public_email', 'Public email', false),
  ('website_url', 'Website', false),
  ('about', 'About', true),
  ('welcome_message', 'Welcome message', true),
];
const _socials = ['facebook', 'instagram', 'x', 'tiktok', 'linkedin', 'youtube'];
const _flags = [
  ('show_prices', 'Show prices', 'Turn off to hide every price on the page.'),
  ('show_hours', 'Show opening hours', 'From the opening hours you set for channels.'),
  ('show_locations', 'Show locations', 'Branch names and addresses.'),
  ('enquiries_enabled', 'Enquiries', 'Customers can send questions.'),
  ('requests_enabled', 'Bookings and requests', 'Customers can ask for bookings, appointments and services. Your team decides.'),
  ('chat_enabled', 'Chat with the AI receptionist', 'Uses your website chat assistant.'),
  ('portal_enabled', 'Customer portal', 'Customers can follow their requests and replies.'),
  ('notify_customers', 'Send customers updates', 'Updates about their own requests only, through a working channel. Never marketing.'),
];
const _metricLabels = {
  'page_views': 'Page views',
  'item_views': 'Item views',
  'enquiries': 'Enquiries',
  'requests': 'Bookings and requests',
  'portal_sign_ins': 'Portal sign-ins',
  'portal_visits': 'Portal visits',
  'submission_rate': 'Submission rate',
  'acceptance_rate': 'Acceptance rate',
  'converted_to_deals': 'Became deals',
  'returning_customers': 'Returning customers',
  'portal_customers': 'Customers using the portal',
};

Color? _hex(String? v) {
  final s = (v ?? '').replaceFirst('#', '');
  if (s.length != 6) return null;
  final n = int.tryParse(s, radix: 16);
  return n == null ? null : Color(0xFF000000 | n);
}

/// Picks one JPEG, PNG or WebP up to 5 MB. Returns (name, bytes) or null.
Future<(String, List<int>)?> _pickImage(BuildContext context) async {
  final picked = await FilePicker.pickFiles(type: FileType.custom, allowedExtensions: ['jpg', 'jpeg', 'png', 'webp']);
  if (picked.isEmpty) return null;
  final f = picked.first;
  final bytes = await f.readAsBytes();
  if (bytes.length > 5 * 1024 * 1024) {
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('That image is larger than 5 MB.')));
    }
    return null;
  }
  return (f.name, bytes);
}

/// A page image that may still be a draft, so it is fetched with sign-in.
class _CxImage extends StatefulWidget {
  final int businessId;
  final Object? id;
  final double width, height;
  const _CxImage({required this.businessId, required this.id, this.width = 64, this.height = 64});
  @override
  State<_CxImage> createState() => _CxImageState();
}

class _CxImageState extends State<_CxImage> {
  static final _cache = <String, Uint8List>{};
  Uint8List? _bytes;

  String get _key => '${widget.businessId}/${widget.id}';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(_CxImage old) {
    super.didUpdateWidget(old);
    if (old.id != widget.id) _load();
  }

  Future<void> _load() async {
    if (widget.id == null) return;
    final hit = _cache[_key];
    if (hit != null) {
      setState(() => _bytes = hit);
      return;
    }
    try {
      final api = DashboardApi.instance;
      final b = Uint8List.fromList(
          await api.bytes('${api.bizPath(widget.businessId)}/public-images/${widget.id}/', 'Could not load image.'));
      _cache[_key] = b;
      if (mounted) setState(() => _bytes = b);
    } catch (_) {/* shown as missing */}
  }

  @override
  Widget build(BuildContext context) => ClipRRect(
    borderRadius: BorderRadius.circular(10),
    child: SizedBox(
      width: widget.width,
      height: widget.height,
      child: _bytes == null
          ? Container(color: LGColors.surface, child: const Icon(Icons.image_outlined, color: LGColors.textMuted))
          : Image.memory(_bytes!, fit: BoxFit.cover),
    ),
  );
}

class CustomerPageScreen extends StatefulWidget {
  final int businessId;
  final String businessName, title;
  const CustomerPageScreen({super.key, required this.businessId, this.businessName = '', this.title = 'Customer page'});
  @override
  State<CustomerPageScreen> createState() => _CustomerPageScreenState();
}

class _CustomerPageScreenState extends State<CustomerPageScreen> with SingleTickerProviderStateMixin {
  late final TabController _tabs = TabController(length: 6, vsync: this);
  final _api = DashboardApi.instance;
  Map<String, dynamic>? _s;
  final _text = <String, TextEditingController>{};
  final _social = <String, TextEditingController>{};
  final _slug = TextEditingController();
  final _primary = TextEditingController();
  final _secondary = TextEditingController();
  final _categories = TextEditingController();
  final _ack = TextEditingController();
  final _bools = <String, bool>{};
  bool _published = false;
  String _buttonStyle = 'rounded';
  List<String> _forms = [];
  Map<String, String> _fieldErrors = {};
  String? _message;
  bool _error = false, _busy = false;

  String get _base => _api.bizPath(widget.businessId);
  bool get _canManage => _s?['can_manage'] == true;

  @override
  void initState() {
    super.initState();
    for (final f in _textFields) {
      _text[f.$1] = TextEditingController();
    }
    for (final k in _socials) {
      _social[k] = TextEditingController();
    }
    _load();
  }

  @override
  void dispose() {
    _tabs.dispose();
    for (final c in [..._text.values, ..._social.values, _slug, _primary, _secondary, _categories, _ack]) {
      c.dispose();
    }
    super.dispose();
  }

  void _fill(Map<String, dynamic> d) {
    _s = d;
    for (final f in _textFields) {
      _text[f.$1]!.text = '${d[f.$1] ?? ''}';
    }
    final links = (d['social_links'] as Map?) ?? const {};
    for (final k in _socials) {
      _social[k]!.text = '${links[k] ?? ''}';
    }
    _slug.text = '${d['slug'] ?? ''}';
    _primary.text = '${d['primary_color'] ?? ''}';
    _secondary.text = '${d['secondary_color'] ?? ''}';
    _ack.text = '${d['acknowledgement_note'] ?? ''}';
    _categories.text = ((d['enquiry_categories'] as List?) ?? const []).join('\n');
    for (final f in _flags) {
      _bools[f.$1] = d[f.$1] == true;
    }
    _published = d['published'] == true;
    _buttonStyle = '${d['button_style'] ?? 'rounded'}';
    _forms = [for (final t in (d['form_templates'] as List? ?? const [])) '$t'];
  }

  void _ok(String m) => setState(() {
    _message = m;
    _error = false;
    _fieldErrors = {};
  });

  void _fail(Object e, String fallback) => setState(() {
    _message = crmError(e, fallback);
    _error = true;
    _fieldErrors = e is FieldErrors ? e.fields : (e is FieldErrorsException ? e.fields : {});
  });

  Future<void> _load() async {
    try {
      final d = await _api.request('GET', '$_base/customer-experience/', 'Could not load the customer page settings.');
      if (mounted) setState(() => _fill(d));
    } catch (e) {
      if (mounted) _fail(e, 'Could not load the customer page settings.');
    }
  }

  Future<void> _save({bool publish = false}) async {
    if (_busy) return;
    if (publish) _published = true;
    setState(() => _busy = true);
    final body = <String, dynamic>{
      for (final f in _textFields) f.$1: _text[f.$1]!.text.trim(),
      ..._bools,
      'published': _published,
      'slug': _slug.text.trim(),
      'primary_color': _primary.text.trim(),
      'secondary_color': _secondary.text.trim(),
      'button_style': _buttonStyle,
      'acknowledgement_note': _ack.text.trim(),
      'form_templates': _forms,
      'social_links': {for (final k in _socials) if (_social[k]!.text.trim().isNotEmpty) k: _social[k]!.text.trim()},
      'enquiry_categories': [for (final l in _categories.text.split('\n')) if (l.trim().isNotEmpty) l.trim()],
    };
    try {
      final d = await _api.request('PATCH', '$_base/customer-experience/', 'Could not save.', body: body);
      if (!mounted) return;
      setState(() => _fill({...?_s, ...d}));
      _ok(d['published'] == true ? 'Saved. Your customer page is published.' : 'Saved. The page is not published yet.');
    } catch (e) {
      if (!mounted) return;
      _fail(e, 'Could not save.');
      // A field error can sit on another tab: open the first one that has an error.
      final keys = _fieldErrors.keys;
      if (keys.any((k) => k == 'slug' || _text.containsKey(k))) {
        _tabs.animateTo(0);
      } else if (keys.any((k) => k.contains('color') || k.startsWith('social_links') || k == 'button_style')) {
        _tabs.animateTo(1);
      } else if (keys.isNotEmpty) {
        _tabs.animateTo(2);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _uploadBrand(String role) async {
    final file = await _pickImage(context);
    if (file == null || _busy) return;
    setState(() => _busy = true);
    try {
      final d = await _api.upload('$_base/customer-experience/$role/', 'image', file.$2, file.$1, 'Could not upload that image.');
      if (!mounted) return;
      setState(() => _fill({...?_s, ...d}));
      _ok(role == 'logo' ? 'Logo updated.' : 'Cover image updated.');
    } catch (e) {
      if (mounted) _fail(e, 'Could not upload that image.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _removeBrand(String role) async {
    try {
      final d = await _api.request('DELETE', '$_base/customer-experience/$role/', 'Could not remove that image.');
      if (!mounted) return;
      setState(() => _fill({...?_s, ...d}));
      _ok('Image removed.');
    } catch (e) {
      if (mounted) _fail(e, 'Could not remove that image.');
    }
  }

  String get _publicUrl => '${ApiClient.baseUrl}${_s?['public_path'] ?? ''}';

  Widget _field(String key, String label, TextEditingController c, {int lines = 1, String? hint}) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: TextField(
      controller: c,
      minLines: lines,
      maxLines: lines == 1 ? 1 : lines + 3,
      enabled: _canManage && !_busy,
      decoration: InputDecoration(labelText: label, hintText: hint, errorText: _fieldErrors[key]),
    ),
  );

  Widget _switch(String title, String subtitle, bool value, ValueChanged<bool> onChanged) => SwitchListTile(
    contentPadding: EdgeInsets.zero,
    value: value,
    onChanged: _canManage && !_busy ? onChanged : null,
    title: Text(title, style: LGText.inter(size: 14, weight: FontWeight.w600)),
    subtitle: Text(subtitle, style: LGText.inter(size: 12, color: LGColors.textMuted)),
  );

  Widget _saveBar() => !_canManage
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            crmNote('Saves Page & details, Branding & links and Customer options together.'),
            FilledButton.icon(
              onPressed: _busy ? null : () => _save(),
              icon: const Icon(Icons.save_outlined),
              label: const Text('Save'),
            ),
          ]),
        );

  Widget _glance() {
    final s = _s!;
    final c1 = _hex(_primary.text) ?? LGColors.cyan;
    final c2 = _hex(_secondary.text) ?? LGColors.purple;
    final name = _text['display_name']!.text.trim().isNotEmpty ? _text['display_name']!.text.trim() : widget.businessName;
    final logo = s['logo'] as Map?;
    final published = s['published'] == true;
    return CrmSection(title: 'At a glance', children: [
      Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(14),
          gradient: LinearGradient(colors: [c1.withValues(alpha: 0.35), c2.withValues(alpha: 0.35)]),
        ),
        child: Row(children: [
          logo != null
              ? _CxImage(businessId: widget.businessId, id: logo['id'], width: 44, height: 44)
              : CircleAvatar(
                  radius: 22,
                  backgroundColor: c1,
                  child: Text(name.isEmpty ? '?' : name[0].toUpperCase(), style: LGText.orbitron(size: 16)),
                ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(name, style: LGText.inter(size: 15, weight: FontWeight.w700)),
              Text(_text['tagline']!.text.trim().isEmpty ? 'Your tagline appears here' : _text['tagline']!.text.trim(),
                  style: LGText.inter(size: 12, color: LGColors.textMuted)),
            ]),
          ),
        ]),
      ),
      const SizedBox(height: 10),
      Row(children: [
        Icon(Icons.circle, size: 10, color: published ? LGColors.green : LGColors.textMuted),
        const SizedBox(width: 6),
        Expanded(
          child: Text(published ? 'Your page is live' : 'Your page is not published yet',
              style: LGText.inter(size: 14, weight: FontWeight.w700)),
        ),
      ]),
      crmNote(published
          ? 'Customers can browse, ask questions and book here.'
          : 'Only you can see it. Publish it when it looks right.'),
      Row(children: [
        Expanded(child: SelectableText(_publicUrl, style: LGText.inter(size: 12, color: LGColors.cyan))),
        IconButton(
          tooltip: 'Copy page address',
          icon: const Icon(Icons.copy_rounded, size: 18),
          onPressed: () {
            Clipboard.setData(ClipboardData(text: _publicUrl));
            ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Address copied.')));
          },
        ),
      ]),
      Wrap(spacing: 8, runSpacing: 8, children: [
        if (!published && _canManage)
          FilledButton.icon(
            onPressed: _busy ? null : () => _save(publish: true),
            icon: const Icon(Icons.rocket_launch_outlined),
            label: const Text('Publish page'),
          ),
        OutlinedButton.icon(
          onPressed: () => launchUrl(Uri.parse(_publicUrl), mode: LaunchMode.externalApplication),
          icon: const Icon(Icons.visibility_outlined),
          label: Text(published ? 'Open page' : 'Preview'),
        ),
      ]),
    ]);
  }

  Widget _pageTab() => ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 32), children: [
    _glance(),
    if (!_canManage)
      crmNote('Only the owner or an admin can change the page or choose what is public. '
          'You can add catalogue items for them to publish.'),
    CrmSection(title: 'Publishing', children: [
      _switch('Published', 'Anyone with the address can see this page.', _published, (v) => setState(() => _published = v)),
      _field('slug', 'Page address (${ApiClient.baseUrl}/b/…)', _slug),
    ]),
    CrmSection(title: 'About your business', children: [
      for (final f in _textFields) _field(f.$1, f.$2, _text[f.$1]!, lines: f.$3 ? 3 : 1),
    ]),
    _saveBar(),
  ]);

  Widget _colour(String key, String label, TextEditingController c) => Row(children: [
    Container(
      width: 28,
      height: 28,
      margin: const EdgeInsets.only(right: 10, bottom: 10),
      decoration: BoxDecoration(
        color: _hex(c.text) ?? LGColors.surface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: LGColors.border),
      ),
    ),
    Expanded(child: _field(key, label, c, hint: '#06b6d4')),
  ]);

  Widget _brandImage(String role) {
    final ref = _s?[role] as Map?;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(role == 'logo' ? 'Logo' : 'Cover image', style: LGText.inter(size: 13, weight: FontWeight.w600)),
      const SizedBox(height: 6),
      if (ref != null)
        _CxImage(businessId: widget.businessId, id: ref['id'], width: role == 'logo' ? 72 : 220, height: 72)
      else
        crmNote('None yet.'),
      if (_canManage)
        Wrap(spacing: 8, children: [
          OutlinedButton.icon(
            onPressed: _busy ? null : () => _uploadBrand(role),
            icon: const Icon(Icons.upload_rounded),
            label: const Text('Upload'),
          ),
          if (ref != null) TextButton(onPressed: _busy ? null : () => _removeBrand(role), child: const Text('Remove')),
        ]),
      const SizedBox(height: 10),
    ]);
  }

  Widget _brandingTab() => ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 32), children: [
    CrmSection(title: 'Branding', children: [
      _colour('primary_color', 'Main colour', _primary),
      _colour('secondary_color', 'Second colour', _secondary),
      DropdownButtonFormField<String>(
        initialValue: const ['rounded', 'pill', 'square'].contains(_buttonStyle) ? _buttonStyle : 'rounded',
        decoration: const InputDecoration(labelText: 'Button style'),
        items: const [
          DropdownMenuItem(value: 'rounded', child: Text('Rounded')),
          DropdownMenuItem(value: 'pill', child: Text('Pill')),
          DropdownMenuItem(value: 'square', child: Text('Square')),
        ],
        onChanged: _canManage ? (v) => setState(() => _buttonStyle = v ?? 'rounded') : null,
      ),
      const SizedBox(height: 14),
      _brandImage('logo'),
      _brandImage('cover'),
      crmNote('JPEG, PNG or WebP up to 5 MB. Images are re-saved without their hidden details (such as location).'),
    ]),
    CrmSection(title: 'Social links', children: [
      for (final k in _socials)
        _field('social_links.$k', k[0].toUpperCase() + k.substring(1), _social[k]!, hint: 'https://'),
    ]),
    _saveBar(),
  ]);

  Widget _customersTab() {
    final forms = (_s?['available_forms'] as List? ?? const []).cast<Map>();
    return ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 32), children: [
      CrmSection(title: 'What customers can do', children: [
        for (final f in _flags) _switch(f.$2, f.$3, _bools[f.$1] ?? false, (v) => setState(() => _bools[f.$1] = v)),
        if ((_bools['portal_enabled'] ?? false) && _s?['sign_in_available'] == false)
          crmNote(
              'Customers can only sign in to the portal with a code once an email or SMS channel is connected and '
              'working. Until then they use the private link they get after sending a request.',
              color: LGColors.warning),
      ]),
      CrmSection(
        title: 'Forms',
        subtitle: 'Which forms customers can choose. Bookings and appointments are requests: '
            'nothing is confirmed until someone on your team accepts it.',
        children: [
          for (final t in forms)
            _switch('${t['name']}', '${t['description'] ?? ''}', _forms.contains('${t['id']}'), (v) {
              setState(() => v ? _forms.add('${t['id']}') : _forms.remove('${t['id']}'));
            }),
          crmErrorText(_fieldErrors['form_templates']),
        ],
      ),
      CrmSection(title: 'Messages', children: [
        _field('enquiry_categories', 'Enquiry topics (one per line)', _categories, lines: 3),
        _field('acknowledgement_note', 'Extra line in the acknowledgement', _ack,
            lines: 3, hint: 'For example: We usually reply within one working day.'),
      ]),
      _saveBar(),
    ]);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: Text(widget.title, style: LGText.orbitron(size: 16)),
      actions: const [PageHelpButton('customer_page')],
      bottom: TabBar(
        controller: _tabs,
        isScrollable: true,
        tabAlignment: TabAlignment.start,
        tabs: const [
          Tab(text: 'Page & details'),
          Tab(text: 'Branding & links'),
          Tab(text: 'Customer options'),
          Tab(text: 'Catalogue'),
          Tab(text: 'Public information'),
          Tab(text: 'Analytics'),
        ],
      ),
    ),
    body: Column(children: [
      if (_message != null)
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
          child: Text(_message!, style: LGText.inter(size: 13, color: _error ? LGColors.danger : LGColors.green)),
        ),
      Expanded(
        child: _s == null
            ? Center(child: _error ? const SizedBox.shrink() : const CircularProgressIndicator())
            : TabBarView(controller: _tabs, children: [
                _pageTab(),
                _brandingTab(),
                _customersTab(),
                _CatalogueTab(businessId: widget.businessId, onMessage: _ok, onError: _fail),
                _PublicInfoTab(businessId: widget.businessId, onMessage: _ok, onError: _fail),
                _AnalyticsTab(businessId: widget.businessId, onError: _fail),
              ]),
      ),
    ]),
  );
}

// ── Catalogue ────────────────────────────────────────────────────────────

class _CatalogueTab extends StatefulWidget {
  final int businessId;
  final void Function(String) onMessage;
  final void Function(Object, String) onError;
  const _CatalogueTab({required this.businessId, required this.onMessage, required this.onError});
  @override
  State<_CatalogueTab> createState() => _CatalogueTabState();
}

class _CatalogueTabState extends State<_CatalogueTab> with AutomaticKeepAliveClientMixin {
  final _api = DashboardApi.instance;
  final _q = TextEditingController();
  String _kind = '', _public = '';
  Map<String, dynamic>? _data;
  List<Map<String, dynamic>> _rows = [];

  @override
  bool get wantKeepAlive => true;

  String get _base => _api.bizPath(widget.businessId);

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
    final params = {'offset': '$offset', 'q': _q.text.trim(), 'kind': _kind, 'public': _public}
      ..removeWhere((_, v) => v.isEmpty);
    try {
      final d = await _api.request('GET', '$_base/catalogue/?${Uri(queryParameters: params).query}', 'Could not load the catalogue.');
      final rows = [for (final r in (d['results'] as List? ?? const [])) (r as Map).cast<String, dynamic>()];
      if (!mounted) return;
      setState(() {
        _data = d;
        _rows = offset > 0 ? [..._rows, ...rows] : rows;
      });
    } catch (e) {
      if (mounted) widget.onError(e, 'Could not load the catalogue.');
    }
  }

  Future<void> _togglePublic(Map<String, dynamic> e) async {
    try {
      await _api.request('PATCH', '$_base/catalogue/${e['id']}/', 'Could not change that item.',
          body: {'is_public': e['is_public'] != true});
      widget.onMessage(e['is_public'] == true ? '${e['title']} is now hidden.' : '${e['title']} is now on the customer page.');
      await _load();
    } catch (err) {
      widget.onError(err, 'Could not change that item.');
    }
  }

  Future<void> _edit(Map<String, dynamic>? e) async {
    final saved = await Navigator.of(context).push<String>(MaterialPageRoute(
      builder: (_) => _ItemEditor(
        businessId: widget.businessId,
        item: e,
        canPublish: _data?['can_publish'] == true,
        categories: [for (final c in (_data?['categories'] as List? ?? const [])) '$c'],
      ),
    ));
    if (saved != null) widget.onMessage(saved);
    if (mounted) _load();
  }

  String _price(Map e) {
    final p = e['price'] ?? (e['data'] as Map?)?['price'];
    if (p == null || '$p'.isEmpty) return '';
    final cur = e['currency'] ?? (e['data'] as Map?)?['currency'] ?? '';
    final max = e['price_max'] ?? (e['data'] as Map?)?['price_max'];
    return ' · $cur $p${max != null && '$max'.isNotEmpty ? ' – $max' : ''}';
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    final canPublish = _data?['can_publish'] == true;
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 32), children: [
        Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Products and services', style: LGText.inter(size: 15, weight: FontWeight.w700)),
              crmNote('Shared with your AI receptionist.'),
            ]),
          ),
          FilledButton.icon(onPressed: () => _edit(null), icon: const Icon(Icons.add), label: const Text('Add item')),
        ]),
        TextField(
          controller: _q,
          textInputAction: TextInputAction.search,
          onSubmitted: (_) => _load(),
          decoration: InputDecoration(
            hintText: 'Search',
            prefixIcon: const Icon(Icons.search),
            suffixIcon: IconButton(icon: const Icon(Icons.arrow_forward), onPressed: _load),
          ),
        ),
        const SizedBox(height: 8),
        Row(children: [
          Expanded(
            child: DropdownButtonFormField<String>(
              initialValue: _kind,
              decoration: const InputDecoration(labelText: 'Kind'),
              items: const [
                DropdownMenuItem(value: '', child: Text('All')),
                DropdownMenuItem(value: 'PRODUCT', child: Text('Products')),
                DropdownMenuItem(value: 'SERVICE', child: Text('Services')),
              ],
              onChanged: (v) {
                _kind = v ?? '';
                _load();
              },
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: DropdownButtonFormField<String>(
              initialValue: _public,
              decoration: const InputDecoration(labelText: 'Visibility'),
              items: const [
                DropdownMenuItem(value: '', child: Text('Public and hidden')),
                DropdownMenuItem(value: '1', child: Text('Public')),
                DropdownMenuItem(value: '0', child: Text('Hidden')),
              ],
              onChanged: (v) {
                _public = v ?? '';
                _load();
              },
            ),
          ),
        ]),
        const SizedBox(height: 12),
        if (_data == null)
          const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()))
        else if (_rows.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 32),
            child: Column(children: [
              const Icon(Icons.sell_outlined, size: 40, color: LGColors.cyan),
              const SizedBox(height: 8),
              Text('No products or services yet', style: LGText.inter(size: 15, weight: FontWeight.w700)),
              crmNote('Add what you sell so customers can browse it.'),
              FilledButton.icon(onPressed: () => _edit(null), icon: const Icon(Icons.add), label: const Text('Add item')),
            ]),
          )
        else
          for (final e in _rows)
            Card(
              child: ListTile(
                onTap: () => _edit(e),
                leading: (e['images'] as List?)?.isNotEmpty == true
                    ? _CxImage(businessId: widget.businessId, id: (e['images'] as List).first['id'], width: 48, height: 48)
                    : Icon(e['kind'] == 'SERVICE' ? Icons.volunteer_activism_outlined : Icons.inventory_2_outlined,
                        color: LGColors.cyan),
                title: Text('${e['title']}', style: LGText.inter(size: 14, weight: FontWeight.w600)),
                subtitle: Text(
                  '${e['kind'] == 'SERVICE' ? 'Service' : 'Product'}'
                  '${(e['category'] ?? '').toString().isNotEmpty ? ' · ${e['category']}' : ''}${_price(e)}',
                  style: LGText.inter(size: 12, color: LGColors.textMuted),
                ),
                trailing: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.end, children: [
                  crmPill(e['is_public'] == true ? 'Public' : 'Hidden', e['is_public'] == true ? LGColors.green : LGColors.textMuted),
                  if (canPublish)
                    InkWell(
                      onTap: () => _togglePublic(e),
                      child: Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: Text(e['is_public'] == true ? 'Hide' : 'Publish',
                            style: LGText.inter(size: 12, color: LGColors.cyan, weight: FontWeight.w600)),
                      ),
                    ),
                ]),
              ),
            ),
        if (_data?['next_offset'] != null)
          TextButton(onPressed: () => _load(offset: _data!['next_offset'] as int), child: const Text('Show more')),
      ]),
    );
  }
}

class _ItemEditor extends StatefulWidget {
  final int businessId;
  final Map<String, dynamic>? item;
  final bool canPublish;
  final List<String> categories;
  const _ItemEditor({required this.businessId, this.item, required this.canPublish, required this.categories});
  @override
  State<_ItemEditor> createState() => _ItemEditorState();
}

class _ItemEditorState extends State<_ItemEditor> {
  final _api = DashboardApi.instance;
  late Map<String, dynamic>? _item = widget.item;
  String _kind = 'PRODUCT';
  bool _isPublic = false, _busy = false;
  List<Map<String, dynamic>> _images = [];
  final _c = {
    for (final k in ['title', 'category', 'price', 'price_max', 'currency', 'availability', 'sort_order', 'body', 'specs', 'variants'])
      k: TextEditingController(),
  };
  String? _error;
  Map<String, String> _fieldErrors = {};

  String get _base => _api.bizPath(widget.businessId);

  @override
  void initState() {
    super.initState();
    _fill(widget.item);
  }

  @override
  void dispose() {
    for (final c in _c.values) {
      c.dispose();
    }
    super.dispose();
  }

  void _fill(Map<String, dynamic>? e) {
    _item = e;
    if (e == null) return;
    final data = (e['data'] as Map?) ?? const {};
    _kind = '${e['kind'] ?? 'PRODUCT'}';
    _isPublic = e['is_public'] == true;
    _images = [for (final i in (e['images'] as List? ?? const [])) (i as Map).cast<String, dynamic>()];
    _c['title']!.text = '${e['title'] ?? ''}';
    _c['category']!.text = '${e['category'] ?? ''}';
    _c['body']!.text = '${e['body'] ?? e['description'] ?? ''}';
    _c['sort_order']!.text = '${e['sort_order'] ?? 0}';
    for (final k in ['price', 'price_max', 'currency', 'availability']) {
      _c[k]!.text = '${data[k] ?? ''}';
    }
    _c['specs']!.text = [for (final p in (data['specs'] as List? ?? const [])) '${p['name']}: ${p['value']}'].join('\n');
    _c['variants']!.text = [
      for (final v in (data['variants'] as List? ?? const []))
        v['price'] != null && '${v['price']}'.isNotEmpty ? '${v['name']}: ${v['price']}' : '${v['name']}'
    ].join('\n');
  }

  List<(String, String)> _pairs(String text) => [
    for (final l in text.split('\n').map((l) => l.trim()).where((l) => l.isNotEmpty))
      l.contains(':') ? (l.substring(0, l.indexOf(':')).trim(), l.substring(l.indexOf(':') + 1).trim()) : (l, ''),
  ];

  Future<void> _save() async {
    if (_busy) return;
    final data = <String, dynamic>{
      for (final k in ['price', 'price_max', 'currency', 'availability'])
        if (_c[k]!.text.trim().isNotEmpty) k: k == 'currency' ? _c[k]!.text.trim().toUpperCase() : _c[k]!.text.trim(),
    };
    final specs = [for (final p in _pairs(_c['specs']!.text)) {'name': p.$1, 'value': p.$2}];
    final variants = [
      for (final p in _pairs(_c['variants']!.text)) p.$2.isEmpty ? {'name': p.$1} : {'name': p.$1, 'price': p.$2},
    ];
    if (specs.isNotEmpty) data['specs'] = specs;
    if (variants.isNotEmpty) data['variants'] = variants;
    final body = <String, dynamic>{
      'title': _c['title']!.text.trim(),
      'body': _c['body']!.text.trim(),
      'data': data,
      'category': _c['category']!.text.trim(),
      'sort_order': int.tryParse(_c['sort_order']!.text.trim()) ?? 0,
      if (widget.canPublish) 'is_public': _isPublic,
    };
    setState(() {
      _busy = true;
      _error = null;
      _fieldErrors = {};
    });
    final isNew = _item == null;
    try {
      final d = isNew
          ? await _api.request('POST', '$_base/catalogue/', 'Could not save the item.', body: {...body, 'kind': _kind})
          : await _api.request('PATCH', '$_base/catalogue/${_item!['id']}/', 'Could not save the item.', body: body);
      if (!mounted) return;
      setState(() => _fill(d));
      if (!isNew) {
        Navigator.pop(context, 'Item saved.');
      } else {
        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('Item added. You can add images now.')));
      }
    } on FieldErrors catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _fieldErrors = e.fields;
        });
      }
    } on FieldErrorsException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _fieldErrors = e.fields;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not save the item.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _addImage() async {
    final file = await _pickImage(context);
    if (file == null || _item == null || _busy) return;
    setState(() => _busy = true);
    try {
      final img = await _api.upload('$_base/catalogue/${_item!['id']}/images/', 'image', file.$2, file.$1,
          'Could not add that image.', fields: {'alt_text': _c['title']!.text.trim()});
      if (mounted) setState(() => _images = [..._images, img]);
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not add that image.'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _removeImage(Map<String, dynamic> img) async {
    try {
      await _api.request('DELETE', '$_base/catalogue/images/${img['id']}/', 'Could not remove that image.');
      if (mounted) setState(() => _images = _images.where((i) => i['id'] != img['id']).toList());
    } catch (e) {
      if (mounted) setState(() => _error = crmError(e, 'Could not remove that image.'));
    }
  }

  Widget _f(String key, String label, {int lines = 1, String? hint, TextInputType? type, String? errorKey}) => Padding(
    padding: const EdgeInsets.only(bottom: 10),
    child: TextField(
      controller: _c[key],
      minLines: lines,
      maxLines: lines == 1 ? 1 : lines + 3,
      keyboardType: type,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        errorText: _fieldErrors[errorKey ?? key] ?? _fieldErrors['data.$key'],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(_item == null ? 'New item' : 'Edit item', style: LGText.orbitron(size: 16))),
    body: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 32), children: [
      if (_item == null)
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: DropdownButtonFormField<String>(
            initialValue: _kind,
            decoration: const InputDecoration(labelText: 'Kind'),
            items: const [
              DropdownMenuItem(value: 'PRODUCT', child: Text('Product')),
              DropdownMenuItem(value: 'SERVICE', child: Text('Service')),
            ],
            onChanged: (v) => setState(() => _kind = v ?? 'PRODUCT'),
          ),
        ),
      _f('title', 'Name'),
      Autocomplete<String>(
        initialValue: TextEditingValue(text: _c['category']!.text),
        optionsBuilder: (v) => widget.categories.where((c) => c.toLowerCase().contains(v.text.toLowerCase())),
        onSelected: (v) => _c['category']!.text = v,
        fieldViewBuilder: (context, ctrl, focus, onSubmit) => Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: TextField(
            controller: ctrl,
            focusNode: focus,
            onChanged: (v) => _c['category']!.text = v,
            decoration: InputDecoration(labelText: 'Category', errorText: _fieldErrors['category']),
          ),
        ),
      ),
      Row(children: [
        Expanded(child: _f('price', 'Price', type: const TextInputType.numberWithOptions(decimal: true))),
        const SizedBox(width: 8),
        Expanded(child: _f('price_max', 'Up to (optional)', type: const TextInputType.numberWithOptions(decimal: true))),
      ]),
      Row(children: [
        Expanded(child: _f('currency', 'Currency', hint: 'UGX')),
        const SizedBox(width: 8),
        Expanded(child: _f('sort_order', 'Order', type: TextInputType.number)),
      ]),
      _f('availability', 'Availability', hint: 'For example: In stock'),
      Wrap(spacing: 6, children: [
        for (final a in ['In stock', 'Limited', 'Out of stock', 'On request'])
          ActionChip(label: Text(a), onPressed: () => setState(() => _c['availability']!.text = a)),
      ]),
      const SizedBox(height: 10),
      _f('body', 'Description', lines: 3),
      _f('specs', 'Details (one "Name: value" per line)', lines: 3, hint: 'Weight: 800 g'),
      _f('variants', 'Options (one "Name: price" per line, price optional)', lines: 2, hint: 'Large: 20000'),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        value: _isPublic,
        onChanged: widget.canPublish ? (v) => setState(() => _isPublic = v) : null,
        title: Text('Show on the customer page', style: LGText.inter(size: 14, weight: FontWeight.w600)),
        subtitle: widget.canPublish
            ? null
            : Text('Only the owner or an admin can publish items.', style: LGText.inter(size: 12, color: LGColors.textMuted)),
      ),
      const SizedBox(height: 8),
      if (_item != null) ...[
        Text('Images (${_images.length}/8)', style: LGText.inter(size: 13, weight: FontWeight.w600)),
        const SizedBox(height: 8),
        Wrap(spacing: 10, runSpacing: 10, children: [
          for (final img in _images)
            Column(children: [
              _CxImage(businessId: widget.businessId, id: img['id'], width: 80, height: 80),
              TextButton(onPressed: () => _removeImage(img), child: const Text('Remove')),
            ]),
          if (_images.length < 8)
            OutlinedButton.icon(
              onPressed: _busy ? null : _addImage,
              icon: const Icon(Icons.add_photo_alternate_outlined),
              label: const Text('Add image'),
            ),
        ]),
      ] else
        crmNote('Save the item first, then add images.'),
      crmErrorText(_error),
      const SizedBox(height: 12),
      FilledButton(onPressed: _busy ? null : _save, child: const Text('Save item')),
      if (_item != null && widget.item == null)
        TextButton(onPressed: () => Navigator.pop(context, 'Item added.'), child: const Text('Done')),
    ]),
  );
}

// ── Public information ───────────────────────────────────────────────────

class _PublicInfoTab extends StatefulWidget {
  final int businessId;
  final void Function(String) onMessage;
  final void Function(Object, String) onError;
  const _PublicInfoTab({required this.businessId, required this.onMessage, required this.onError});
  @override
  State<_PublicInfoTab> createState() => _PublicInfoTabState();
}

class _PublicInfoTabState extends State<_PublicInfoTab> {
  final _api = DashboardApi.instance;
  Map<String, dynamic>? _data;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await _api.request('GET', '${_api.bizPath(widget.businessId)}/public-info/', 'Could not load public information.');
      if (mounted) setState(() => _data = d);
    } catch (e) {
      if (mounted) widget.onError(e, 'Could not load public information.');
    }
  }

  Future<void> _toggle(Map e, bool on) async {
    setState(() => _busy = true);
    try {
      await _api.request('PATCH', '${_api.bizPath(widget.businessId)}/public-info/${e['id']}/', 'Could not change that entry.',
          body: {'is_public': on});
      setState(() => e['is_public'] = on);
      widget.onMessage(on ? '${e['title']} is now public.' : '${e['title']} is now hidden.');
    } catch (err) {
      widget.onError(err, 'Could not change that entry.');
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final rows = (_data?['results'] as List? ?? const []).cast<Map>();
    final canPublish = _data?['can_publish'] == true;
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 32), children: [
        CrmSection(
          title: 'Public information',
          subtitle: 'Choose which business information customers can read. Edit it in Business information.',
          children: [
            if (_data == null)
              const Center(child: CircularProgressIndicator())
            else if (rows.isEmpty)
              crmNote('No entries of these kinds yet.')
            else
              for (final e in rows)
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  value: e['is_public'] == true,
                  onChanged: canPublish && !_busy ? (v) => _toggle(e, v) : null,
                  title: Text('${e['title']}', style: LGText.inter(size: 14, weight: FontWeight.w600)),
                  subtitle: Text('${e['kind_label'] ?? ''} · ${e['is_public'] == true ? 'Public' : 'Hidden'}',
                      style: LGText.inter(size: 12, color: LGColors.textMuted)),
                ),
          ],
        ),
      ]),
    );
  }
}

// ── Analytics ────────────────────────────────────────────────────────────

class _AnalyticsTab extends StatefulWidget {
  final int businessId;
  final void Function(Object, String) onError;
  const _AnalyticsTab({required this.businessId, required this.onError});
  @override
  State<_AnalyticsTab> createState() => _AnalyticsTabState();
}

class _AnalyticsTabState extends State<_AnalyticsTab> {
  final _api = DashboardApi.instance;
  int _days = 30;
  Map<String, dynamic>? _stats;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _stats = null);
    try {
      final d = await _api.request(
          'GET', '${_api.bizPath(widget.businessId)}/customer-experience/analytics/?days=$_days', 'Could not load analytics.');
      if (mounted) setState(() => _stats = d);
    } catch (e) {
      if (mounted) widget.onError(e, 'Could not load analytics.');
    }
  }

  Widget _metric(String key, Map m) {
    final value = m['basis'] == 'insufficient_data'
        ? 'Not enough data yet'
        : m['value'] == null
            ? '–'
            : '${m['value']}${key.endsWith('_rate') ? '%' : ''}';
    final basis = m['basis'] == 'recorded' ? 'Recorded' : m['basis'] == 'derived' ? 'Calculated' : '';
    final note = '${m['note'] ?? ''}';
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(border: Border.all(color: LGColors.border), borderRadius: BorderRadius.circular(12)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(_metricLabels[key] ?? key, style: LGText.inter(size: 12, color: LGColors.textMuted)),
        const SizedBox(height: 4),
        Text(value, style: LGText.inter(size: m['basis'] == 'insufficient_data' ? 12 : 22, weight: FontWeight.w800)),
        if (basis.isNotEmpty || note.isNotEmpty)
          Text([basis, note].where((s) => s.isNotEmpty).join(' · '), style: LGText.inter(size: 11, color: LGColors.textMuted)),
      ]),
    );
  }

  @override
  Widget build(BuildContext context) {
    final metrics = ((_stats?['metrics'] as Map?) ?? const {}).cast<String, dynamic>();
    final top = (_stats?['top_items'] as List? ?? const []).cast<Map>();
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 32), children: [
        Row(children: [
          Expanded(child: Text('Customer page analytics', style: LGText.inter(size: 15, weight: FontWeight.w700))),
          DropdownButton<int>(
            value: _days,
            items: const [
              DropdownMenuItem(value: 7, child: Text('Last 7 days')),
              DropdownMenuItem(value: 30, child: Text('Last 30 days')),
              DropdownMenuItem(value: 90, child: Text('Last 90 days')),
            ],
            onChanged: (v) {
              _days = v ?? 30;
              _load();
            },
          ),
        ]),
        crmNote('Real visits and requests. Rates appear once there is enough data.'
            '${_stats?['scoped'] == true ? ' Requests cover only the locations and departments you can see.' : ''}'),
        const SizedBox(height: 8),
        if (_stats == null)
          const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()))
        else ...[
          LayoutBuilder(
            builder: (context, c) {
              final w = (c.maxWidth - 10) / 2;
              return Wrap(spacing: 10, runSpacing: 10, children: [
                for (final e in metrics.entries) SizedBox(width: w, child: _metric(e.key, (e.value as Map))),
              ]);
            },
          ),
          if (top.isNotEmpty) ...[
            const SizedBox(height: 16),
            CrmSection(title: 'Most viewed items', children: [
              for (final (i, t) in top.indexed)
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: Text('${i + 1}', style: LGText.orbitron(size: 14, color: LGColors.cyan)),
                  title: Text('${t['title']}', style: LGText.inter(size: 13)),
                  trailing: Text('${t['views']} views', style: LGText.inter(size: 12, weight: FontWeight.w700)),
                ),
            ]),
          ],
        ],
      ]),
    );
  }
}
