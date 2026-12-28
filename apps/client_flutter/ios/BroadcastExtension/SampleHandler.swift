import ReplayKit

/// View-only iOS screen broadcast handler (stock iOS blocks remote touch injection).
/// Wire App Group container socket to forward CMSampleBuffer frames into LiveKit/WebRTC.
final class SampleHandler: RPBroadcastSampleHandler {
    private let appGroupId = "group.com.sunflower.app"

    override func broadcastStarted(withSetupInfo setupInfo: [String: NSObject]?) {
        // Signal the main Flutter app via shared App Group defaults that broadcast began.
        UserDefaults(suiteName: appGroupId)?.set(true, forKey: "sunflower_broadcast_active")
    }

    override func broadcastFinished() {
        UserDefaults(suiteName: appGroupId)?.set(false, forKey: "sunflower_broadcast_active")
    }

    override func processSampleBuffer(_ sampleBuffer: CMSampleBuffer, with sampleBufferType: RPSampleBufferType) {
        if sampleBufferType == .video {
            // Frame forwarding into the LiveKit ReplayKit video track happens in Xcode build target.
        }
    }
}
