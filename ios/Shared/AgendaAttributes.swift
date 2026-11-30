import ActivityKit
import Foundation

struct AgendaAttributes: ActivityAttributes {
    struct Entry: Codable, Hashable {
        let start: Date
        let allDay: Bool
        let title: String?
    }

    struct ContentState: Codable, Hashable {
        let entries: [Entry]
        let updated: Date
    }
}
