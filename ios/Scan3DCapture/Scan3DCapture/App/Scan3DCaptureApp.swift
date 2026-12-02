import SwiftUI

@main
struct Scan3DCaptureApp: App {
    @State private var store = CaptureStore()

    var body: some Scene {
        WindowGroup {
            HomeView()
                .environment(store)
        }
    }
}
