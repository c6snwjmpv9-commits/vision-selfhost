import SwiftUI
import EventKit
import EventKitUI

private struct Draft: Identifiable {
    let id = UUID()
    let event: EKEvent
}

struct AppleCalendarView: View {
    @State private var store = EKEventStore()
    @State private var text = ""
    @State private var day = Date()
    @State private var draft: Draft?
    @State private var message = ""
    @State private var freeTimes: [DateInterval]?
    @State private var querying = false

    var body: some View {
        NavigationStack {
            Form {
                Section("Neuer Termin") {
                    TextField("Zahnarzt morgen um 15 Uhr", text: $text, axis: .vertical)
                    Button("Termin prüfen") { prepareEvent() }
                        .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                AgendaControls(store: store)
                Section("Freie Zeiten von 8 bis 20 Uhr") {
                    DatePicker("Tag", selection: $day, displayedComponents: .date)
                        .disabled(querying)
                        .onChange(of: day) { freeTimes = nil }
                    Button("Freie Zeiten anzeigen") { Task { await findFreeTimes() } }
                        .disabled(querying)
                    if let freeTimes {
                        if freeTimes.isEmpty { Text("Kein freies Zeitfenster mehr.") }
                        ForEach(freeTimes, id: \.start) { interval in
                            Text("\(interval.start.formatted(date: .omitted, time: .shortened)) – \(interval.end.formatted(date: .omitted, time: .shortened))")
                        }
                    }
                }
                if !message.isEmpty { Text(message) }
            }
            .navigationTitle("Apple Kalender")
            .sheet(item: $draft) { item in
                EventEditor(store: store, event: item.event) { action in
                    draft = nil
                    if action == .saved {
                        text = ""
                        freeTimes = nil
                        message = "Termin in Apple Kalender gespeichert."
                    }
                }
            }
        }
    }

    private func prepareEvent() {
        let source = text as NSString
        let detector = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.date.rawValue)
        let match = detector?.firstMatch(in: text, range: NSRange(location: 0, length: source.length))
        let title = match.map { source.replacingCharacters(in: $0.range, with: "") } ?? text
        let event = EKEvent(eventStore: store)
        event.title = title.trimmingCharacters(in: .whitespacesAndNewlines)
        if event.title.isEmpty { event.title = "Termin" }
        event.startDate = match?.date ?? Date()
        let duration = match?.duration ?? 0
        event.endDate = event.startDate.addingTimeInterval(duration > 0 ? duration : 3600)
        message = ""
        draft = Draft(event: event)
    }

    @MainActor
    private func findFreeTimes() async {
        querying = true
        defer { querying = false }
        freeTimes = nil
        message = ""
        do {
            guard try await store.requestFullAccessToEvents() else {
                message = "Erlaube Vision in den iPhone-Einstellungen vollen Kalenderzugriff, um freie Zeiten zu sehen."
                return
            }
            let calendar = Calendar.current
            guard let morning = calendar.date(bySettingHour: 8, minute: 0, second: 0, of: day),
                  let evening = calendar.date(bySettingHour: 20, minute: 0, second: 0, of: day) else { return }
            let predicate = store.predicateForEvents(withStart: morning, end: evening, calendars: nil)
            let events = store.events(matching: predicate).filter { $0.status != .canceled && $0.availability != .free }
            var cursor = max(morning, Date())
            var gaps: [DateInterval] = []
            for event in events.sorted(by: { $0.startDate < $1.startDate }) where event.endDate > cursor && event.startDate < evening {
                if event.startDate > cursor { gaps.append(DateInterval(start: cursor, end: event.startDate)) }
                cursor = max(cursor, event.endDate)
            }
            if cursor < evening { gaps.append(DateInterval(start: cursor, end: evening)) }
            freeTimes = gaps
        } catch {
            message = "Kalenderzugriff fehlgeschlagen. \(error.localizedDescription)"
        }
    }
}

private struct EventEditor: UIViewControllerRepresentable {
    let store: EKEventStore
    let event: EKEvent
    let finish: (EKEventEditViewAction) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(finish: finish) }

    func makeUIViewController(context: Context) -> EKEventEditViewController {
        let editor = EKEventEditViewController()
        editor.eventStore = store
        editor.event = event
        editor.editViewDelegate = context.coordinator
        return editor
    }

    func updateUIViewController(_ editor: EKEventEditViewController, context: Context) {}

    final class Coordinator: NSObject, EKEventEditViewDelegate {
        let finish: (EKEventEditViewAction) -> Void
        init(finish: @escaping (EKEventEditViewAction) -> Void) { self.finish = finish }
        func eventEditViewController(_ controller: EKEventEditViewController, didCompleteWith action: EKEventEditViewAction) {
            finish(action)
        }
    }
}
