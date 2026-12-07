import 'package:leadgenius_mobile/widgets/app_loader.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../home_shell.dart';
import '../../services/api_client.dart';
import '../../services/session.dart';
import '../../services/social_auth.dart';
import '../../theme.dart';
import '../../widgets/brand_logo.dart';
import '../customer/customer_screens.dart';
import 'terms_screen.dart';

const _background = Color(0xFF090C10);
const _accent = Color(0xFF63E8F5);
const _muted = Color(0xFF939BA5);

enum _Mode { signIn, signUp, forgot, reset, emailLink }

class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key, this.api, this.socialAuth, this.initialLink});
  final ApiClient? api;
  final SocialAuth? socialAuth;
  final Uri? initialLink;

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  _Mode _mode = _Mode.signIn;
  final _form = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _otp = TextEditingController();
  final _link = TextEditingController();
  late final ApiClient _api = widget.api ?? ApiClient.instance;
  late final SocialAuth _social = widget.socialAuth ?? SocialAuth();
  Map<String, dynamic> _config = {};
  bool _loadingConfig = true, _configFailed = false;
  bool _visible = false, _accepted = false, _busy = false;
  bool _requires2fa = false, _sent = false;
  String? _error, _notice, _resetToken;
  String? _pendingProvider;
  SocialCredential? _pendingCredential;

  @override
  void initState() {
    super.initState();
    _loadConfig();
    if (widget.initialLink != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _consumeLink(widget.initialLink!);
      });
    }
  }

  @override
  void dispose() {
    for (final c in [_username, _email, _password, _otp, _link]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _loadConfig() async {
    setState(() {
      _loadingConfig = true;
      _configFailed = false;
    });
    try {
      final config = await _api.socialConfig();
      if (mounted) setState(() => _config = config);
    } catch (_) {
      if (mounted) setState(() => _configFailed = true);
    } finally {
      if (mounted) setState(() => _loadingConfig = false);
    }
  }

  void _switch(_Mode mode) {
    if (_busy) return;
    FocusScope.of(context).unfocus();
    _form.currentState?.reset();
    setState(() {
      _mode = mode;
      _error = null;
      _notice = null;
      _visible = false;
      _requires2fa = false;
      _pendingCredential = null;
      _pendingProvider = null;
      _otp.clear();
      _password.clear();
      _sent = false;
      _resetToken = null;
      if (mode == _Mode.signUp) _accepted = false;
    });
  }

  Future<void> _run(Future<void> Function() action) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      await action();
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        if (e.requires2fa) {
          _requires2fa = true;
          _mode = _Mode.signIn;
        }
      });
    } on PlatformException catch (e) {
      if (mounted && !['CANCELED', 'sign_in_canceled'].contains(e.code)) {
        setState(
          () => _error =
              'Social sign-in is unavailable. Please try again or use your password.',
        );
      }
    } catch (_) {
      if (mounted) {
        setState(
          () => _error =
              'Could not reach the server. Check your connection and try again.',
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Saves the session, shows a success snackbar, and opens the app once
  /// the user has had a moment to read it.
  Future<void> _complete(
    AuthResult auth, {
    String message = 'Signed in — welcome back!',
  }) async {
    await Session.instance.save(auth);
    if (!mounted) return;
    TextInput.finishAutofillContext();
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(message),
          behavior: SnackBarBehavior.floating,
          backgroundColor: const Color(0xFF10B981),
          duration: const Duration(milliseconds: 1800),
        ),
      );
    await Future<void>.delayed(const Duration(milliseconds: 1500));
    if (!mounted) return;
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(builder: (_) => const HomeShell()),
      (_) => false,
    );
  }

  Future<AuthResult> _exchange(String provider, SocialCredential credential) =>
      provider == 'Google'
      ? _api.google(
          idToken: credential.token,
          termsAccepted: _mode == _Mode.signUp ? _accepted : true,
          otp: _otp.text.trim(),
        )
      : _api.apple(
          idToken: credential.token,
          name: credential.name,
          termsAccepted: _mode == _Mode.signUp ? _accepted : true,
          otp: _otp.text.trim(),
        );

  void _socialSignIn(String provider) {
    if (_busy || (_mode == _Mode.signUp && !_accepted)) return;
    _run(() async {
      final credential = provider == 'Google'
          ? await _social.google(_config['google_client_id'] as String)
          : await _social.apple(
              _config['apple_client_id'] as String,
              _config['apple_mobile_redirect_uri'] as String? ?? '',
            );
      if (credential == null || !mounted) return;
      try {
        await _complete(
          await _exchange(provider, credential),
          message: 'Signed in with $provider — welcome!',
        );
      } on ApiException catch (e) {
        if (e.requires2fa) {
          _pendingCredential = credential;
          _pendingProvider = provider;
        }
        rethrow;
      }
    });
  }

  void _submit() {
    if (_busy || !(_form.currentState?.validate() ?? false)) return;
    if (_mode == _Mode.signUp && !_accepted) return;
    _run(() async {
      switch (_mode) {
        case _Mode.signIn:
          final auth = _pendingCredential != null
              ? await _exchange(_pendingProvider!, _pendingCredential!)
              : await _api.login(
                  username: _username.text.trim(),
                  password: _password.text,
                  otp: _otp.text.trim(),
                );
          await _complete(auth);
        case _Mode.signUp:
          await _api.register(
            username: _username.text.trim(),
            email: _email.text.trim(),
            password: _password.text,
            termsAccepted: _accepted,
          );
          try {
            await _complete(
              await _api.login(
                username: _username.text.trim(),
                password: _password.text,
              ),
              message: 'Account created — welcome to LeadGenius!',
            );
          } catch (_) {
            if (!mounted) return;
            setState(() {
              _mode = _Mode.signIn;
              _notice = 'Account created. Sign in to continue.';
              _password.clear();
            });
          }
        case _Mode.forgot:
          await _api.requestPasswordReset(_email.text.trim());
          if (mounted) setState(() => _sent = true);
        case _Mode.reset:
          await _api.confirmPasswordReset(_resetToken!, _password.text);
          if (!mounted) return;
          setState(() {
            _mode = _Mode.signIn;
            _password.clear();
            _resetToken = null;
            _visible = false;
            _notice = 'Password reset. Sign in with your new password.';
          });
        case _Mode.emailLink:
          await _processLink(Uri.parse(_link.text.trim()));
      }
    });
  }

  void _consumeLink(Uri link) => _run(() => _processLink(link));

  Future<void> _processLink(Uri link) async {
    final reset = link.queryParameters['reset_token'];
    final verify = link.queryParameters['verify_token'];
    if ((reset == null || reset.isEmpty) &&
        (verify == null || verify.isEmpty)) {
      throw ApiException(
        'Paste the complete reset or verification link from your email.',
      );
    }
    if (verify != null && verify.isNotEmpty) await _api.verifyEmail(verify);
    if (!mounted) return;
    setState(() {
      _link.clear();
      _password.clear();
      _visible = false;
      _requires2fa = false;
      _pendingCredential = null;
      _pendingProvider = null;
      _otp.clear();
      _resetToken = reset;
      _mode = reset != null && reset.isNotEmpty ? _Mode.reset : _Mode.signIn;
      if (verify != null) _notice = 'Email verified. You’re ready to sign in.';
    });
  }

  void _terms(String section) => Navigator.of(context).push(
    MaterialPageRoute(builder: (_) => TermsScreen(initialSection: section)),
  );

  @override
  Widget build(BuildContext context) {
    final signIn = _mode == _Mode.signIn;
    final signUp = _mode == _Mode.signUp;
    final authMode = signIn || signUp;
    final title = switch (_mode) {
      _Mode.signIn => _requires2fa ? 'One more\nstep.' : 'Welcome\nback.',
      _Mode.signUp => 'Make your\nnext move.',
      _Mode.forgot => _sent ? 'Check your\ninbox.' : 'Let’s get\nyou back.',
      _Mode.reset => 'A fresh\nstart.',
      _Mode.emailLink => 'You’ve got\na link.',
    };
    final subtitle = switch (_mode) {
      _Mode.signIn =>
        _requires2fa
            ? 'Enter the 6-digit code from your authenticator app.'
            : 'Your business. Your conversations. All here.',
      _Mode.signUp => 'Create your account. Connect your business next.',
      _Mode.forgot =>
        _sent
            ? 'If an account exists for ${_email.text.trim()}, a reset link has been sent.'
            : 'Enter your account email for a password reset link.',
      _Mode.reset => 'Choose a new password for your account.',
      _Mode.emailLink =>
        'Paste a password reset or verification link from your LeadGenius email.',
    };
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.light.copyWith(
        statusBarColor: Colors.transparent,
        systemNavigationBarColor: _background,
      ),
      child: Scaffold(
        backgroundColor: _background,
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 480),
              child: SingleChildScrollView(
                keyboardDismissBehavior:
                    ScrollViewKeyboardDismissBehavior.onDrag,
                padding: const EdgeInsets.fromLTRB(28, 16, 28, 28),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        const BrandLogo(size: 40),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Text(
                                'leadgenius',
                                style: LGText.inter(
                                  size: 18,
                                  weight: FontWeight.w700,
                                  color: Colors.white,
                                ).copyWith(letterSpacing: -.7),
                              ),
                            ),
                          ),
                        ),
                        if (!authMode)
                          IconButton(
                            tooltip: 'Back to sign in',
                            onPressed: _busy
                                ? null
                                : () => _switch(_Mode.signIn),
                            icon: const Icon(Icons.close_rounded),
                          ),
                      ],
                    ),
                    const SizedBox(height: 36),
                    Text(
                      title,
                      style: LGText.inter(
                        size: 43,
                        height: 1.08,
                        weight: FontWeight.w800,
                        color: Colors.white,
                      ).copyWith(letterSpacing: -1.8),
                    ),
                    const SizedBox(height: 14),
                    Text(
                      subtitle,
                      style: LGText.inter(
                        size: 15,
                        height: 1.55,
                        color: _muted,
                      ),
                    ),
                    const SizedBox(height: 30),
                    Form(
                      key: _form,
                      child: AutofillGroup(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            if (authMode && _pendingCredential == null) ...[
                              _field(
                                'Username',
                                _username,
                                hints: [
                                  signUp
                                      ? AutofillHints.newUsername
                                      : AutofillHints.username,
                                ],
                              ),
                              if (signUp) _emailField(),
                              _passwordField(
                                signUp ? 'Create password' : 'Password',
                                newPassword: signUp,
                              ),
                            ],
                            if (signIn && _requires2fa)
                              _field(
                                'Authenticator code',
                                _otp,
                                keyboard: TextInputType.number,
                                hints: const [AutofillHints.oneTimeCode],
                                formatters: [
                                  FilteringTextInputFormatter.digitsOnly,
                                  LengthLimitingTextInputFormatter(6),
                                ],
                                validator: (v) =>
                                    RegExp(r'^\d{6}$').hasMatch(v ?? '')
                                    ? null
                                    : 'Enter the 6-digit code.',
                              ),
                            if (signIn && !_requires2fa)
                              Align(
                                alignment: Alignment.centerRight,
                                child: TextButton(
                                  onPressed: _busy
                                      ? null
                                      : () => _switch(_Mode.forgot),
                                  style: TextButton.styleFrom(
                                    foregroundColor: _muted,
                                  ),
                                  child: const Text('Forgot password?'),
                                ),
                              ),
                            if (signUp) ...[
                              Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Checkbox(
                                    value: _accepted,
                                    activeColor: _accent,
                                    checkColor: _background,
                                    onChanged: _busy
                                        ? null
                                        : (v) => setState(
                                            () => _accepted = v ?? false,
                                          ),
                                  ),
                                  Expanded(
                                    child: Padding(
                                      padding: const EdgeInsets.only(top: 10),
                                      child: Text(
                                        'I agree to the Terms of Service and Privacy Policy.',
                                        style: LGText.inter(
                                          size: 13,
                                          height: 1.5,
                                          color: _muted,
                                        ),
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                              Wrap(
                                spacing: 4,
                                children: [
                                  TextButton(
                                    onPressed: () => _terms('tos'),
                                    child: const Text('Terms of Service'),
                                  ),
                                  TextButton(
                                    onPressed: () => _terms('privacy'),
                                    child: const Text('Privacy Policy'),
                                  ),
                                ],
                              ),
                            ],
                            if (_mode == _Mode.forgot && !_sent) _emailField(),
                            if (_mode == _Mode.reset)
                              _passwordField('New password', newPassword: true),
                            if (_mode == _Mode.emailLink)
                              _field(
                                'Email link',
                                _link,
                                keyboard: TextInputType.url,
                                validator: (v) {
                                  final uri = Uri.tryParse(v?.trim() ?? '');
                                  return uri != null &&
                                          (uri.queryParameters.containsKey(
                                                'reset_token',
                                              ) ||
                                              uri.queryParameters.containsKey(
                                                'verify_token',
                                              ))
                                      ? null
                                      : 'Paste the complete link from your email.';
                                },
                              ),
                          ],
                        ),
                      ),
                    ),
                    if (_error != null || _notice != null)
                      Padding(
                        padding: const EdgeInsets.only(top: 8, bottom: 16),
                        child: Semantics(
                          liveRegion: true,
                          child: Text(
                            _error ?? _notice!,
                            style: LGText.inter(
                              size: 14,
                              height: 1.5,
                              color: _error != null
                                  ? const Color(0xFFFF9B9B)
                                  : _accent,
                            ),
                          ),
                        ),
                      ),
                    if (!(_mode == _Mode.forgot && _sent)) ...[
                      const SizedBox(height: 8),
                      FilledButton(
                        onPressed: _busy || (signUp && !_accepted)
                            ? null
                            : _submit,
                        style: FilledButton.styleFrom(
                          backgroundColor: _accent,
                          foregroundColor: _background,
                          disabledBackgroundColor: const Color(0xFF202A30),
                          disabledForegroundColor: _muted,
                          minimumSize: const Size.fromHeight(56),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 20,
                            vertical: 16,
                          ),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(16),
                          ),
                        ),
                        child: _busy
                            ? const SizedBox.square(
                                dimension: 22,
                                child: AppLoader(compact: true, color: _accent),
                              )
                            : Row(
                                mainAxisAlignment:
                                    MainAxisAlignment.spaceBetween,
                                children: [
                                  Flexible(
                                    child: Text(
                                      switch (_mode) {
                                        _Mode.signIn =>
                                          _requires2fa
                                              ? 'Verify & sign in'
                                              : 'Sign in',
                                        _Mode.signUp => 'Create account',
                                        _Mode.forgot => 'Send reset link',
                                        _Mode.reset => 'Reset password',
                                        _Mode.emailLink => 'Open email link',
                                      },
                                      style: const TextStyle(
                                        fontSize: 16,
                                        fontWeight: FontWeight.w700,
                                      ),
                                    ),
                                  ),
                                  const Icon(
                                    Icons.arrow_forward_rounded,
                                    size: 21,
                                  ),
                                ],
                              ),
                      ),
                    ],
                    if (authMode && !_requires2fa) ...[
                      if (_loadingConfig)
                        const Padding(
                          padding: EdgeInsets.all(16),
                          child: Center(
                            child: SizedBox.square(
                              dimension: 18,
                              child: AppLoader(compact: true),
                            ),
                          ),
                        ),
                      if (_configFailed)
                        TextButton(
                          onPressed: _busy ? null : _loadConfig,
                          child: const Text('Retry loading sign-in options'),
                        ),
                      if (['google_client_id', 'apple_client_id'].any(
                        (key) => (_config[key] as String? ?? '').isNotEmpty,
                      )) ...[
                        const SizedBox(height: 24),
                        Row(
                          children: [
                            const Expanded(
                              child: Divider(color: Color(0xFF252C33)),
                            ),
                            Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 14,
                              ),
                              child: Text(
                                'or continue with',
                                style: LGText.inter(size: 12, color: _muted),
                              ),
                            ),
                            const Expanded(
                              child: Divider(color: Color(0xFF252C33)),
                            ),
                          ],
                        ),
                        const SizedBox(height: 16),
                        for (final provider in ['Google', 'Apple'])
                          if ((_config['${provider.toLowerCase()}_client_id']
                                      as String? ??
                                  '')
                              .isNotEmpty)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 10),
                              child: OutlinedButton.icon(
                                onPressed: _busy || (signUp && !_accepted)
                                    ? null
                                    : () => _socialSignIn(provider),
                                icon: Icon(
                                  provider == 'Google'
                                      ? Icons.g_mobiledata_rounded
                                      : Icons.apple_rounded,
                                  size: 27,
                                ),
                                label: Text('Continue with $provider'),
                                style: OutlinedButton.styleFrom(
                                  foregroundColor: Colors.white,
                                  disabledForegroundColor: _muted,
                                  minimumSize: const Size.fromHeight(52),
                                  side: const BorderSide(
                                    color: Color(0xFF30373F),
                                  ),
                                  shape: RoundedRectangleBorder(
                                    borderRadius: BorderRadius.circular(16),
                                  ),
                                ),
                              ),
                            ),
                      ],
                      const SizedBox(height: 12),
                      TextButton(
                        onPressed: _busy
                            ? null
                            : () =>
                                  _switch(signIn ? _Mode.signUp : _Mode.signIn),
                        child: Text(
                          signIn
                              ? 'New here? Create an account'
                              : 'Already have an account? Sign in',
                        ),
                      ),
                    ],
                    if (_requires2fa)
                      TextButton(
                        onPressed: _busy ? null : () => _switch(_Mode.signIn),
                        child: const Text('Use a different sign-in method'),
                      ),
                    if (_mode == _Mode.forgot || signIn && !_requires2fa)
                      TextButton(
                        onPressed: _busy
                            ? null
                            : () => _switch(_Mode.emailLink),
                        style: TextButton.styleFrom(foregroundColor: _muted),
                        child: const Text('Have an email link?'),
                      ),
                    if (!authMode)
                      TextButton(
                        onPressed: _busy ? null : () => _switch(_Mode.signIn),
                        child: const Text('Back to sign in'),
                      ),
                    if (_mode == _Mode.signIn && !_requires2fa) ...[
                      const SizedBox(height: 8),
                      // Customers of a business use its page without a
                      // LeadGenius account (docs/CUSTOMER_EXPERIENCE.md §12).
                      TextButton.icon(
                        key: const Key('customer-mode'),
                        onPressed: _busy
                            ? null
                            : () => Navigator.of(context).push(
                                MaterialPageRoute(
                                  builder: (_) => const CustomerEntryScreen(),
                                ),
                              ),
                        style: TextButton.styleFrom(foregroundColor: _muted),
                        icon: const Icon(Icons.storefront_outlined, size: 18),
                        label: const Text(
                          'Customer of a business? Open its page',
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _emailField() => _field(
    'Email',
    _email,
    keyboard: TextInputType.emailAddress,
    hints: const [AutofillHints.email],
    validator: (v) =>
        RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$').hasMatch(v?.trim() ?? '')
        ? null
        : 'Enter a valid email address.',
  );

  Widget _passwordField(String label, {required bool newPassword}) => _field(
    label,
    _password,
    password: true,
    hints: [newPassword ? AutofillHints.newPassword : AutofillHints.password],
    helper: newPassword ? 'At least 8 characters.' : null,
    validator: (v) => (v ?? '').isEmpty
        ? 'Enter your password.'
        : newPassword && v!.length < 8
        ? 'Use at least 8 characters.'
        : null,
  );

  Widget _field(
    String label,
    TextEditingController controller, {
    bool password = false,
    TextInputType? keyboard,
    List<String>? hints,
    String? helper,
    String? Function(String?)? validator,
    List<TextInputFormatter>? formatters,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 16),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: LGText.inter(
            size: 13,
            weight: FontWeight.w600,
            color: const Color(0xFFCCD2D8),
          ),
        ),
        const SizedBox(height: 8),
        TextFormField(
          key: ValueKey('${_mode.name}-$label'),
          controller: controller,
          enabled: !_busy,
          obscureText: password && !_visible,
          autocorrect: false,
          enableSuggestions: false,
          keyboardType: keyboard,
          autofillHints: hints,
          inputFormatters: formatters,
          textInputAction: TextInputAction.next,
          style: LGText.inter(size: 15, color: Colors.white),
          validator:
              validator ??
              (v) => (v?.trim().isEmpty ?? true)
                  ? 'Enter your ${label.toLowerCase()}.'
                  : null,
          decoration: InputDecoration(
            hintText: label,
            helperText: helper,
            helperStyle: const TextStyle(color: _muted),
            filled: true,
            fillColor: const Color(0xFF12171D),
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 16,
              vertical: 17,
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: Color(0xFF252C33)),
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: _accent),
            ),
            suffixIcon: password
                ? IconButton(
                    tooltip: _visible ? 'Hide password' : 'Show password',
                    onPressed: _busy
                        ? null
                        : () => setState(() => _visible = !_visible),
                    icon: Icon(
                      _visible
                          ? Icons.visibility_off_outlined
                          : Icons.visibility_outlined,
                      size: 21,
                      color: _muted,
                    ),
                  )
                : null,
          ),
        ),
      ],
    ),
  );
}
