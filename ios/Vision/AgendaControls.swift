import ActivityKit
import EventKit
import SwiftUI

struct AgendaControls: View {
    let store: EKEventStore
    @Environment(\.scenePhase) private var phase
    @AppStorage("agendaShowsTitles") private var showTitles = false
    @State private var running = false
    @State private var busy = false
    @State private var message = ""

    private var activities: [Activity<AgendaAttributes>] { Activity<AgendaAttributes>.activities }

    var body: some View {
        Section("Sperrbildschirm") {
            Toggle("Termintitel anzeigen", isOn: $showTitles)
            Button(running ? "Anzeige beenden" : "Heutige Termine anzeigen") {
                Task {
                    if running { await stop() } else { await start() }
                }
            }
            if !message.isEmpty { Text(message) }
        }
        .disabled(busy)
        .task { await refresh() }
        .onChange(of: phase) { if phase == .active { Task { await refresh() } } }
        .onChange(of: showTitles) { Task { await refresh() } }
        .onReceive(NotificationCenter.default.publisher(for: .EKEventStoreChanged)) { _ in
            if phase == .active { Task { await refresh() } }
        }
    }

    private func content() -> ActivityContent<AgendaAttributes.ContentState> {
        let now = Date()
        let midnight = Calendar.current.dateInterval(of: .day, for: now)!.end
        let predicate = store.predicateForEvents(withStart: now, end: midnight, calendars: nil)
        let events = store.events(matching: predicate)
            .filter { $0.status != .canceled && $0.endDate > now && $0.startDate < midnight }
            .sorted {
                if $0.isAllDay != $1.isAllDay { return !$0.isAllDay }
                return $0.startDate < $1.startDate
            }
        let entries = events.prefix(3).map { event in
            let title = String(decoding: (event.title ?? "Termin").utf8.prefix(120), as: UTF8.self)
            return AgendaAttributes.Entry(start: event.startDate, allDay: event.isAllDay, title: showTitles ? title : nil)
        }
        return ActivityContent(state: .init(entries: entries, updated: now), staleDate: midnight)
    }

    @MainActor
    private func start() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        message = ""
        guard ActivityAuthorizationInfo().areActivitiesEnabled else {
            message = "Aktiviere Live-Aktivitäten in den iPhone-Einstellungen für Vision."
            return
        }
        do {
            guard try await store.requestFullAccessToEvents() else {
                message = "Erlaube Vision in den Einstellungen vollen Kalenderzugriff."
                return
            }
            if activities.isEmpty {
                _ = try Activity.request(attributes: AgendaAttributes(), content: content(), pushType: nil)
            }
            await refresh()
        } catch { message = error.localizedDescription }
    }

    @MainActor
    private func refresh() async {
        let current = activities
        running = !current.isEmpty
        guard running else { return }
        guard EKEventStore.authorizationStatus(for: .event) == .fullAccess else {
            await stop()
            return
        }
        let data = content()
        for activity in current { await activity.update(data) }
    }

    @MainActor
    private func stop() async {
        for activity in activities { await activity.end(nil, dismissalPolicy: .immediate) }
        running = false
        message = ""
    }
}
