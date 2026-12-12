import 'package:leadgenius_mobile/widgets/app_loader.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../services/dashboard_api.dart';
import '../state/app_state.dart';
import '../theme.dart';
import 'feed_screen.dart';
import '../services/guide.dart';

class PerformanceScreen extends StatefulWidget {
  const PerformanceScreen({super.key});
  @override
  State<PerformanceScreen> createState() => _PerformanceScreenState();
}

class _PerformanceScreenState extends State<PerformanceScreen> {
  Future<List<(Business, BusinessSummary?)>>? _future;
  String _query = '';
  String _ids = '';
  Future<List<(Business, BusinessSummary?)>> _load(
    List<Business> businesses,
  ) async {
    // Keep individual failures visible without hiding the other businesses.
    final rows = <(Business, BusinessSummary?)>[];
    for (var offset = 0; offset < businesses.length; offset += 4) {
      rows.addAll(
        await Future.wait(
          businesses.skip(offset).take(4).map((b) async {
            try {
              return (b, await DashboardApi.instance.summary(b.id));
            } catch (_) {
              return (b, null);
            }
          }),
        ),
      );
    }
    rows.sort(
      (a, b) => (b.$2?.escalatedConversations ?? -1).compareTo(
        a.$2?.escalatedConversations ?? -1,
      ),
    );
    return rows;
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final ids = app.businesses.map((b) => b.id).join(',');
    if (_future == null || ids != _ids) {
      _ids = ids;
      _future = _load(app.businesses);
    }
    return AppRefreshIndicator(
      onRefresh: () async {
        final future = _load(app.businesses);
        setState(() {
          _future = future;
        });
        await future;
      },
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(20),
        children: [
          GuideTarget(
            'performance.metrics',
            child: const LGPageHeading(
              title: 'Business pulse',
              subtitle:
                  'All businesses · all time. Those needing a reply appear first.',
            ),
          ),
          const SizedBox(height: 24),
          TextField(
            decoration: const InputDecoration(
              hintText: 'Find a business',
              prefixIcon: Icon(Icons.search),
            ),
            onChanged: (v) => setState(() => _query = v.trim().toLowerCase()),
          ),
          const SizedBox(height: 20),
          FutureBuilder<List<(Business, BusinessSummary?)>>(
            future: _future,
            builder: (context, snapshot) {
              if (!snapshot.hasData) {
                return const Padding(
                  padding: EdgeInsets.all(32),
                  child: Center(child: AppLoader()),
                );
              }
              final rows = snapshot.data!
                  .where((row) => row.$1.name.toLowerCase().contains(_query))
                  .toList();
              if (rows.isEmpty) {
                return const LGEmptyState(
                  icon: Icons.search_off,
                  title: 'No matches',
                  subtitle: 'Try a different business name.',
                );
              }
              return Column(
                children: rows.map((row) {
                  final (business, summary) = row;
                  return Padding(
                    padding: const EdgeInsets.only(bottom: 14),
                    child: LGPanel(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  business.name,
                                  style: LGText.inter(
                                    size: 17,
                                    weight: FontWeight.w700,
                                  ),
                                ),
                              ),
                              LGStatusPill(label: business.status),
                            ],
                          ),
                          const SizedBox(height: 20),
                          if (summary == null)
                            const Text(
                              'Could not load activity. Pull down to retry.',
                            )
                          else
                            Wrap(
                              spacing: 24,
                              runSpacing: 14,
                              children: [
                                _metric(
                                  '${summary.totalConversations}',
                                  'Chats',
                                ),
                                _metric('${summary.capturedLeads}', 'Leads'),
                                _metric(
                                  '${summary.escalatedConversations}',
                                  'Need a reply',
                                ),
                              ],
                            ),
                          const SizedBox(height: 16),
                          OutlinedButton.icon(
                            onPressed: () {
                              app.selectBusiness(business.id);
                              Navigator.of(context).push(
                                MaterialPageRoute(
                                  builder: (_) => ChangeNotifierProvider.value(
                                    value: app,
                                    child: Scaffold(
                                      appBar: AppBar(
                                        title: Text(business.name),
                                      ),
                                      body: const FeedScreen(),
                                    ),
                                  ),
                                ),
                              );
                            },
                            icon: const Icon(Icons.arrow_forward, size: 16),
                            label: const Text('Open business'),
                          ),
                        ],
                      ),
                    ),
                  );
                }).toList(),
              );
            },
          ),
        ],
      ),
    );
  }

  Widget _metric(String value, String label) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(value, style: LGText.orbitron(size: 22, color: LGColors.cyan)),
      const SizedBox(height: 4),
      Text(label, style: LGText.inter(size: 12, color: LGColors.textMuted)),
    ],
  );
}
