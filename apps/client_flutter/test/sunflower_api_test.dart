import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sunflower_client/core/sunflower_api.dart';

void main() {
  test('iOS capabilities remain strictly view-only', () {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    final caps = DeviceCapabilities.forCurrentPlatform();
    expect(caps.screenShare, isTrue);
    expect(caps.remoteInput, isFalse);
    expect(caps.shellExec, isFalse);
    expect(caps.screenMode, ScreenControlMode.viewOnly);
    debugDefaultTargetPlatformOverride = null;
  });

  test('Android capabilities allow full remote control without shell', () {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    final caps = DeviceCapabilities.forCurrentPlatform();
    expect(caps.remoteInput, isTrue);
    expect(caps.shellExec, isFalse);
    expect(caps.screenMode, ScreenControlMode.fullControl);
    debugDefaultTargetPlatformOverride = null;
  });
}
