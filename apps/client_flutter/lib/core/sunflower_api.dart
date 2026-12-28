import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

/// Client-side platform truth mirroring sunflower_protocol.
enum ScreenControlMode { fullControl, viewOnly, none }

class DeviceCapabilities {
  final bool screenShare;
  final bool remoteInput;
  final bool shellExec;
  final bool appIntents;
  final ScreenControlMode screenMode;

  const DeviceCapabilities({
    required this.screenShare,
    required this.remoteInput,
    required this.shellExec,
    required this.appIntents,
    required this.screenMode,
  });

  factory DeviceCapabilities.forCurrentPlatform() {
    switch (defaultTargetPlatform) {
      case TargetPlatform.iOS:
        // Stock iOS sandboxes block remote OS-wide touch/keyboard injection.
        return const DeviceCapabilities(
          screenShare: true,
          remoteInput: false,
          shellExec: false,
          appIntents: true,
          screenMode: ScreenControlMode.viewOnly,
        );
      case TargetPlatform.android:
        return const DeviceCapabilities(
          screenShare: true,
          remoteInput: true,
          shellExec: false,
          appIntents: true,
          screenMode: ScreenControlMode.fullControl,
        );
      default:
        return const DeviceCapabilities(
          screenShare: true,
          remoteInput: true,
          shellExec: true,
          appIntents: true,
          screenMode: ScreenControlMode.fullControl,
        );
    }
  }

  Map<String, dynamic> toJson() => {
        'screen_share': screenShare,
        'remote_input': remoteInput,
        'shell_exec': shellExec,
        'app_intents': appIntents,
        'notifications': true,
        'voice_wake_word': defaultTargetPlatform != TargetPlatform.iOS,
        'screen_mode': screenMode == ScreenControlMode.viewOnly
            ? 'view_only'
            : screenMode == ScreenControlMode.none
                ? 'none'
                : 'full_control',
      };
}

class SunflowerApiClient {
  final String baseUrl;
  String? jwtToken;
  final http.Client _http;

  SunflowerApiClient({
    required this.baseUrl,
    this.jwtToken,
    http.Client? httpClient,
  }) : _http = httpClient ?? http.Client();

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        if (jwtToken != null && jwtToken!.isNotEmpty)
          'Authorization': 'Bearer $jwtToken',
      };

  Future<Map<String, dynamic>> checkHealth() async {
    final res = await _http.get(Uri.parse('$baseUrl/health'));
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> fetchLiveKitToken(String room) async {
    final res = await _http.post(
      Uri.parse('$baseUrl/livekit/token'),
      headers: _headers,
      body: jsonEncode({'room': room}),
    );
    if (res.statusCode != 200) {
      throw StateError('LiveKit token request failed (${res.statusCode}): ${res.body}');
    }
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<Map<String, dynamic>> startStudySession({
    required String topic,
    String persona = 'classic',
    int plannedMinutes = 90,
  }) async {
    final res = await _http.post(
      Uri.parse('$baseUrl/study/sessions'),
      headers: _headers,
      body: jsonEncode({
        'topic': topic,
        'persona': persona,
        'planned_minutes': plannedMinutes,
      }),
    );
    if (res.statusCode != 200) {
      throw StateError('Failed to start study session (${res.statusCode})');
    }
    return jsonDecode(res.body) as Map<String, dynamic>;
  }

  Future<List<dynamic>> fetchDueFlashcards() async {
    final res = await _http.get(
      Uri.parse('$baseUrl/study/flashcards/due'),
      headers: _headers,
    );
    if (res.statusCode != 200) {
      throw StateError('Failed to load flashcards (${res.statusCode})');
    }
    return jsonDecode(res.body) as List<dynamic>;
  }
}
