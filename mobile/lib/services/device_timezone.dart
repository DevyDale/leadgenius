// The phone's IANA time zone (e.g. Australia/Sydney). A business's dates -
// a restaurant's "today", bookings, follow-ups - use its time zone, so the
// app sends this when a business is created and fills it once for a
// business that has none (backend BusinessSerializer.timezone).
import 'package:flutter_timezone/flutter_timezone.dart';

/// Replaceable in tests.
Future<String?> Function() deviceTimezone = () async {
  try {
    final zone = (await FlutterTimezone.getLocalTimezone()).identifier;
    return zone.contains('/') ? zone : null; // "UTC"/abbreviations are no better than nothing
  } catch (_) {
    return null;
  }
};
