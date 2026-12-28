import AppIntents
import Foundation

/// Exposes Sunflower Study Mode to Siri, Action Button, and Apple Shortcuts.
struct StartSunflowerStudyIntent: AppIntent {
    static var title: LocalizedStringResource = "Start Sunflower Study Session"
    static var description = IntentDescription("Opens Sunflower ready for a human-like voice study session.")
    static var openAppWhenRun: Bool = true

    @Parameter(title: "Topic")
    var topic: String?

    func perform() async throws -> some IntentResult {
        UserDefaults.standard.set(topic ?? "", forKey: "sunflower_pending_study_topic")
        return .result()
    }
}
