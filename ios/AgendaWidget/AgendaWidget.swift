import ActivityKit
import SwiftUI
import WidgetKit

@main
struct AgendaWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: AgendaAttributes.self) { context in
            AgendaCard(state: context.state, stale: context.isStale)
                .padding()
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.center) {
                    AgendaCard(state: context.state, stale: context.isStale)
                }
            } compactLeading: {
                Image(systemName: "calendar")
            } compactTrailing: {
                if !context.isStale, let entry = context.state.entries.first {
                    timeLabel(entry)
                } else {
                    Image(systemName: "calendar.day.timeline.left")
                }
            } minimal: {
                Image(systemName: "calendar")
            }
        }
    }
}

private func timeLabel(_ entry: AgendaAttributes.Entry) -> Text {
    entry.allDay ? Text("Ganztägig") : Text(entry.start, style: .time)
}

private struct AgendaCard: View {
    let state: AgendaAttributes.ContentState
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Label("Termine heute", systemImage: "calendar").font(.headline)
                Spacer()
                Text("Stand \(state.updated, style: .time)").font(.caption).foregroundStyle(.secondary)
            }
            if stale {
                Text("Vision für aktuelle Termine öffnen.")
            } else if state.entries.isEmpty {
                Text("Heute keine weiteren Termine.")
            } else {
                ForEach(state.entries.indices, id: \.self) { index in
                    let entry = state.entries[index]
                    HStack {
                        timeLabel(entry).monospacedDigit()
                        Text(entry.title ?? "Termin").lineLimit(1)
                    }
                }
            }
        }
    }
}
