import 'dart:convert';
import 'dart:math';
import 'package:flutter_web_auth_2/flutter_web_auth_2.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'api_client.dart';

class SocialCredential {
  const SocialCredential(this.token, {this.name});
  final String token;
  final String? name;
}

class SocialAuth {
  Future<SocialCredential?> google(String clientId) async {
    final account = await GoogleSignIn(
      scopes: const ['email'],
      serverClientId: clientId,
    ).signIn();
    if (account == null) return null;
    final token = (await account.authentication).idToken;
    if (token == null) {
      throw ApiException('Google did not return an identity token.');
    }
    return SocialCredential(token);
  }

  /// Uses the same Apple Services ID and server token verification as the web.
  Future<SocialCredential?> apple(String clientId, String redirectUrl) async {
    final redirect = Uri.tryParse(redirectUrl);
    if (redirect == null ||
        redirect.scheme != 'https' ||
        redirect.host.isEmpty) {
      throw ApiException(
        'Apple sign-in is not available right now. Please use your username and password.',
      );
    }
    final random = Random.secure();
    final state = base64UrlEncode(
      List.generate(32, (_) => random.nextInt(256)),
    );
    final url = Uri.https('appleid.apple.com', '/auth/authorize', {
      'client_id': clientId,
      'redirect_uri': redirect.toString(),
      'response_type': 'code id_token',
      'response_mode': 'form_post',
      'scope': 'name email',
      'state': state,
    });
    final result = Uri.parse(
      await FlutterWebAuth2.authenticate(
        url: url.toString(),
        callbackUrlScheme: 'leadgenius-auth',
      ),
    );
    if (result.scheme != 'leadgenius-auth' ||
        result.host != 'callback' ||
        result.queryParameters['state'] != state) {
      throw ApiException('Could not verify Apple sign-in. Please try again.');
    }
    if (result.queryParameters['error'] == 'user_cancelled_authorize') {
      return null;
    }
    final token = result.queryParameters['id_token'];
    if (token == null || token.isEmpty) {
      throw ApiException('Apple sign-in failed. Please try again.');
    }
    String? name;
    final user = result.queryParameters['user'];
    if (user != null) {
      try {
        final parts = (jsonDecode(user) as Map)['name'] as Map?;
        name = [
          parts?['firstName'],
          parts?['lastName'],
        ].whereType<String>().join(' ').trim();
      } catch (_) {
        /* Name is optional; the server verifies the token. */
      }
    }
    return SocialCredential(token, name: name);
  }
}
