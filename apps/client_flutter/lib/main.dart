import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'core/sunflower_api.dart';

void main() {
  runApp(const SunflowerApp());
}

class SunflowerApp extends StatelessWidget {
  const SunflowerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Sunflower',
      debugShowCheckedModeBanner: false,
      theme: ThemeData.dark(useMaterial3: true).copyWith(
        scaffoldBackgroundColor: const Color(0xFF0F0D0A),
        colorScheme: const ColorScheme.dark(
          primary: Color(0xFFF5B301),
          secondary: Color(0xFFFFCF56),
          surface: Color(0xFF191510),
        ),
      ),
      home: const SunflowerHomePage(),
    );
  }
}

class SunflowerHomePage extends StatefulWidget {
  const SunflowerHomePage({super.key});

  @override
  State<SunflowerHomePage> createState() => _SunflowerHomePageState();
}

class _SunflowerHomePageState extends State<SunflowerHomePage> {
  int _tabIndex = 0;
  final _serverCtrl = TextEditingController(text: 'http://127.0.0.1:8000');
  final _agentCtrl = TextEditingController(text: 'http://127.0.0.1:8001');
  final _topicCtrl = TextEditingController(text: 'Operating Systems');
  String _persona = 'classic';
  String _statusLine = 'Ready';
  Timer? _frameTimer;
  Uint8List? _remoteFrame;

  DeviceCapabilities get _caps => DeviceCapabilities.forCurrentPlatform();

  @override
  void dispose() {
    _frameTimer?.cancel();
    _serverCtrl.dispose();
    _agentCtrl.dispose();
    _topicCtrl.dispose();
    super.dispose();
  }

  Future<void> _checkBackend() async {
    try {
      final api = SunflowerApiClient(baseUrl: _serverCtrl.text.trim());
      final health = await api.checkHealth();
      setState(() => _statusLine = 'Backend OK: ${health['service']}');
    } catch (e) {
      setState(() => _statusLine = 'Offline: $e');
    }
  }

  void _toggleScreenPoll(bool start) {
    _frameTimer?.cancel();
    if (!start) {
      setState(() => _frameTimer = null);
      return;
    }
    _frameTimer = Timer.periodic(const Duration(milliseconds: 400), (_) async {
      try {
        final res = await http.get(Uri.parse('${_agentCtrl.text.trim()}/agent/screen/frame?max_width=960'));
        if (res.statusCode == 200 && mounted) {
          setState(() => _remoteFrame = res.bodyBytes);
        }
      } catch (_) {}
    });
  }

  Future<void> _sendTap(Offset local, Size size) async {
    if (size.width <= 0 || size.height <= 0) return;
    final x = (local.dx / size.width).clamp(0.0, 1.0);
    final y = (local.dy / size.height).clamp(0.0, 1.0);
    try {
      final res = await http.post(
        Uri.parse('${_agentCtrl.text.trim()}/agent/remote/input'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'kind': 'click', 'x': x, 'y': y, 'button': 'left'}),
      );
      setState(() => _statusLine = 'Remote click status: ${res.statusCode}');
    } catch (e) {
      setState(() => _statusLine = 'Tap failed: $e');
    }
  }

  Future<void> _engageKillSwitch() async {
    try {
      await http.post(
        Uri.parse('${_agentCtrl.text.trim()}/agent/kill'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'reason': 'flutter emergency stop'}),
      );
      _toggleScreenPoll(false);
      setState(() => _statusLine = 'KILL SWITCH ENGAGED');
    } catch (e) {
      setState(() => _statusLine = 'Kill switch error: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      _buildVoiceTab(),
      _buildStudyTab(),
      _buildRemoteTab(),
    ];

    return Scaffold(
      appBar: AppBar(
        title: const Text('Sunflower'),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: Chip(
              label: Text(
                _caps.screenMode == ScreenControlMode.viewOnly ? 'iOS view-only' : 'Full control',
              ),
            ),
          ),
          IconButton(
            tooltip: 'Emergency Kill Switch',
            icon: const Icon(Icons.pan_tool, color: Color(0xFFE2554C)),
            onPressed: _engageKillSwitch,
          ),
        ],
      ),
      body: pages[_tabIndex],
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tabIndex,
        onDestinationSelected: (i) => setState(() => _tabIndex = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.mic), label: 'Voice'),
          NavigationDestination(icon: Icon(Icons.menu_book), label: 'Study Mode'),
          NavigationDestination(icon: Icon(Icons.desktop_windows), label: 'Remote PC'),
        ],
      ),
    );
  }

  Widget _buildVoiceTab() {
    return Padding(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Center(
            child: Container(
              width: 112,
              height: 112,
              decoration: const BoxDecoration(
                shape: BoxShape.circle,
                gradient: RadialGradient(
                  colors: [Color(0xFFFFE699), Color(0xFFF5B301), Color(0xFF8F5C00)],
                ),
                boxShadow: [
                  BoxShadow(color: Color(0x99F5B301), blurRadius: 36, spreadRadius: 6),
                ],
              ),
              child: const Icon(Icons.wb_sunny_outlined, size: 48, color: Color(0xFF1A1306)),
            ),
          ),
          const SizedBox(height: 24),
          TextField(controller: _serverCtrl, decoration: const InputDecoration(labelText: 'Control API URL')),
          const SizedBox(height: 12),
          TextField(controller: _agentCtrl, decoration: const InputDecoration(labelText: 'Windows Agent URL')),
          const SizedBox(height: 16),
          ElevatedButton.icon(
            onPressed: _checkBackend,
            icon: const Icon(Icons.wifi_tethering),
            label: const Text('Check Backend Connection'),
          ),
          const SizedBox(height: 16),
          Text(_statusLine, textAlign: TextAlign.center),
        ],
      ),
    );
  }

  Widget _buildStudyTab() {
    return Padding(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(controller: _topicCtrl, decoration: const InputDecoration(labelText: 'Study Topic')),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            initialValue: _persona,
            decoration: const InputDecoration(labelText: 'Sunflower Persona'),
            items: const [
              DropdownMenuItem(value: 'classic', child: Text('Classic (Jarvis-like)')),
              DropdownMenuItem(value: 'mentor', child: Text('Warm Mentor')),
              DropdownMenuItem(value: 'drill', child: Text('Rapid Drill Coach')),
            ],
            onChanged: (v) => setState(() => _persona = v ?? 'classic'),
          ),
          const SizedBox(height: 16),
          const Text('Designed for unbroken 1–2 hour sessions via Gemini Live compression & session resumption.'),
        ],
      ),
    );
  }

  Widget _buildRemoteTab() {
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              ElevatedButton(onPressed: () => _toggleScreenPoll(true), child: const Text('Start Stream')),
              const SizedBox(width: 8),
              OutlinedButton(onPressed: () => _toggleScreenPoll(false), child: const Text('Stop')),
            ],
          ),
          const SizedBox(height: 12),
          Expanded(
            child: LayoutBuilder(
              builder: (context, constraints) {
                final size = Size(constraints.maxWidth, constraints.maxHeight);
                return GestureDetector(
                  onTapUp: (d) => _sendTap(d.localPosition, size),
                  child: Container(
                    decoration: BoxDecoration(
                      color: const Color(0xFF0C0A07),
                      border: Border.all(color: const Color(0xFF3A2F21)),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: _remoteFrame == null
                        ? const Center(child: Text('No frame yet — start Windows agent and tap Start Stream.'))
                        : Image.memory(_remoteFrame!, fit: BoxFit.contain, gaplessPlayback: true),
                  ),
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}
