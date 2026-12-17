import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:patient_interface/models.dart';
import 'package:patient_interface/simulator_inbox.dart';

GlucoseReading _reading(
  String id, {
  String source = 'simulator',
  double value = 47,
}) => GlucoseReading(
  id: id,
  value: value,
  at: DateTime.utc(2026, 12, 17, 12),
  source: source,
);

AlertItem _alert(GlucoseReading r) => AlertItem(
  id: r.id,
  type: 'critical_low',
  message: '',
  at: r.at,
  read: false,
);

/// Lets the stream and the work it starts finish.
Future<void> _settle() => Future<void>.delayed(Duration.zero);

/// An inbox on a stream the test feeds, noting what it was asked to do.
class _Harness {
  _Harness({this.testAccount = true}) {
    inbox = SimulatorInbox(
      isTestAccount: () async => testAccount,
      readings: () => source.stream,
      raiseAlert: (r) async {
        if (failNext) {
          failNext = false;
          throw Exception('offline');
        }
        raised.add(r.id);
        return _alert(r);
      },
      onNew: (readings, alerts, live) => calls.add((
        ids: [for (final r in readings) r.id],
        alerts: alerts.length,
        live: live,
      )),
    );
  }

  final bool testAccount;
  final source = StreamController<List<GlucoseReading>>.broadcast();
  final raised = <String>[];
  final calls = <({List<String> ids, int alerts, bool live})>[];
  bool failNext = false;
  late final SimulatorInbox inbox;

  Future<void> send(List<GlucoseReading> list) async {
    source.add(list);
    await _settle();
  }
}

void main() {
  test('an account that is not a test one is never listened to', () async {
    final h = _Harness(testAccount: false);
    await h.inbox.start();
    expect(h.source.hasListener, isFalse);
  });

  test('an alert is marked simulated only for a simulator reading', () {
    expect(_alert(_reading('simulator-1797511304')).simulated, isTrue);
    expect(_alert(_reading('manual-1797511304')).simulated, isFalse);
    expect(_alert(_reading('sos-1797511304000')).simulated, isFalse);
  });

  test('only simulator readings are handled', () async {
    final h = _Harness();
    await h.inbox.start();
    await h.send([_reading('m1', source: 'manual'), _reading('s1')]);
    expect(h.raised, ['s1']);
    expect(h.calls.single.ids, ['s1']);
    expect(h.calls.single.alerts, 1);
  });

  test('a reading seen before is not handled again', () async {
    final h = _Harness();
    await h.inbox.start();
    await h.send([_reading('s1')]);
    await h.send([_reading('s2'), _reading('s1')]);
    expect(h.raised, ['s1', 's2']);
  });

  test('readings are handled oldest first and reported newest first', () async {
    final h = _Harness();
    await h.inbox.start();
    await h.send([_reading('s2'), _reading('s1')]);
    expect(h.raised, ['s1', 's2']);
    expect(h.calls.single.ids, ['s2', 's1']);
  });

  test('readings stored before the app listened are not live', () async {
    final h = _Harness();
    await h.inbox.start();
    await h.send([_reading('s1')]);
    await h.send([_reading('s2'), _reading('s1')]);
    expect(h.calls.map((c) => c.live), [false, true]);
  });

  test('a reading that failed is tried again', () async {
    final h = _Harness();
    await h.inbox.start();
    h.failNext = true;
    await h.send([_reading('s1')]);
    expect(h.raised, isEmpty);
    await h.send([_reading('s1')]);
    expect(h.raised, ['s1']);
  });

  test('nothing is handled after stop', () async {
    final h = _Harness();
    await h.inbox.start();
    h.inbox.stop();
    await h.send([_reading('s1')]);
    expect(h.raised, isEmpty);
    expect(h.calls, isEmpty);
  });
}
