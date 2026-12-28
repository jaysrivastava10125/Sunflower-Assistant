import 'package:flutter/services.dart';

/// Bridges Flutter to native Android (MediaProjection + AccessibilityService)
/// and iOS (ReplayKit Broadcast Extension + App Intents) channels.
class NativePlatformBridge {
  static const MethodChannel _channel = MethodChannel('sunflower/platform_bridge');

  Future<bool> requestScreenShare() async {
    final ok = await _channel.invokeMethod<bool>('requestScreenShare');
    return ok ?? false;
  }

  Future<bool> performRemoteTap(double normX, double normY) async {
    final ok = await _channel.invokeMethod<bool>('performRemoteTap', {
      'x': normX.clamp(0.0, 1.0),
      'y': normY.clamp(0.0, 1.0),
    });
    return ok ?? false;
  }

  Future<bool> performRemoteSwipe(
    double startX,
    double startY,
    double endX,
    double endY,
    int durationMs,
  ) async {
    final ok = await _channel.invokeMethod<bool>('performRemoteSwipe', {
      'startX': startX.clamp(0.0, 1.0),
      'startY': startY.clamp(0.0, 1.0),
      'endX': endX.clamp(0.0, 1.0),
      'endY': endY.clamp(0.0, 1.0),
      'durationMs': durationMs.clamp(50, 2000),
    });
    return ok ?? false;
  }

  Future<bool> triggerShortcut(String name) async {
    final ok = await _channel.invokeMethod<bool>('triggerShortcut', {'name': name});
    return ok ?? false;
  }
}
