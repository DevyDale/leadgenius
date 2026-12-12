import 'package:flutter_test/flutter_test.dart';
import 'package:leadgenius_mobile/services/dashboard_api.dart';
import 'package:leadgenius_mobile/services/live_alerts.dart';

QuickActions _q({List<Map<String, dynamic>> esc = const [], List<Map<String, dynamic>> leads = const []}) =>
    QuickActions.fromJson({'escalated': esc, 'new_leads': leads, 'overdue': []});

Map<String, dynamic> _conv(int id, String urgency) => {
  'business_id': 1, 'business_name': 'Sheena Dentals', 'conversation_id': id, 'urgency': urgency,
  'last_message': 'My tooth hurts', 'waiting_since': '2026-12-10T10:00:00Z',
};

void main() {
  test('only new items at or above the business urgency pop up', () {
    final q = _q(esc: [_conv(1, 'HIGH'), _conv(2, 'MEDIUM'), _conv(3, 'CRITICAL')]);
    final alerts = newAlerts(q, {'c3'}, {1: 'HIGH'});
    expect(alerts.map((a) => a.key), ['c1']);
    expect(newAlerts(q, {}, {1: 'MEDIUM'}).length, 3);
  });

  test('new leads pop up once', () {
    final q = _q(leads: [
      {'business_id': 1, 'business_name': 'Sheena Dentals', 'lead_id': 9, 'name': 'Amina', 'contact': '0772',
       'urgency': 'MEDIUM', 'created_at': '2026-12-10T10:00:00Z'},
    ]);
    expect(newAlerts(q, {}, const {}).single.title, 'New lead: Amina');
    expect(newAlerts(q, allKeys(q), const {}), isEmpty);
  });
}
