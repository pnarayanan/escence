import SwiftUI

private struct CookChipStyle: ButtonStyle {
    let active: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13, weight: .bold))
            .foregroundStyle(active ? Theme.accentDark : Theme.forest)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(
                Capsule(style: .continuous)
                    .fill(active ? Theme.accentSoft : Color.white)
            )
            .overlay(
                Capsule(style: .continuous)
                    .stroke(active ? Theme.accent : Theme.lineStrong, lineWidth: 1)
            )
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}

struct CookView: View {
    @StateObject private var model: CookViewModel
    @State private var showPreferences = false

    init(
        api: APIClient,
        token: String,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        _model = StateObject(
            wrappedValue: CookViewModel(
                api: api,
                token: token,
                onUnauthorized: onUnauthorized
            )
        )
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let actionError = model.actionError {
                    ErrorBanner(message: actionError, onDismiss: model.clearActionError)
                }
                if !model.hasLoaded {
                    if let loadError = model.loadError {
                        cookLoadFailure(loadError)
                    } else {
                        cookLoading
                    }
                } else {
                    cookCard
                }
            }
            .padding(.horizontal, 18)
            .padding(.top, 20)
            .padding(.bottom, 36)
            .frame(maxWidth: 720)
            .frame(maxWidth: .infinity)
        }
        .refreshable {
            await model.load()
        }
        .task {
            await model.loadIfNeeded()
        }
        .onAppear {
            if model.hasLoaded {
                Task { await model.load() }
            }
        }
        .sheet(isPresented: $showPreferences) {
            MealPreferencesSheet(initial: model.preferences) { preferences in
                await model.savePreferences(preferences)
            }
        }
    }

    private var cookLoading: some View {
        VStack(alignment: .leading, spacing: 14) {
            Eyebrow(text: "Cook")
            Text("From your kitchen")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
            HStack(spacing: 10) {
                ProgressView()
                    .tint(Theme.accent)
                Text("Finding meal ideas…")
                    .font(.system(size: 14))
                    .foregroundStyle(Theme.muted)
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private func cookLoadFailure(_ message: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Eyebrow(text: "Cook")
            Text("Couldn’t load meal ideas")
                .font(Theme.serifTitle)
                .foregroundStyle(Theme.ink)
            Text(message)
                .font(.system(size: 15))
                .foregroundStyle(Theme.inkSoft)
                .fixedSize(horizontal: false, vertical: true)
            Button("Try again") {
                Task { await model.load() }
            }
            .buttonStyle(PillButtonStyle(kind: .primary))
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private var cookCard: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 5) {
                    Eyebrow(text: "Cook")
                    Text("From your kitchen")
                        .font(Theme.serifTitle)
                        .foregroundStyle(Theme.ink)
                }
                Spacer(minLength: 8)
                Button("Preferences") {
                    showPreferences = true
                }
                .buttonStyle(PillButtonStyle(kind: .ghost))
                .padding(.top, 2)
            }

            Text(CookFormat.preferencesSummary(model.preferences))
                .font(.system(size: 13))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)

            mealFilterChips
                .padding(.top, 14)

            if model.ideas.isEmpty {
                emptyIdeas
                    .padding(.top, 14)
            } else {
                VStack(spacing: 12) {
                    ForEach(model.ideas) { idea in
                        MealIdeaCard(
                            idea: idea,
                            isAdding: model.isAdding(idea),
                            isAdded: model.isAdded(idea),
                            onAddMissing: { Task { await model.addMissing(for: idea) } }
                        )
                    }
                }
                .padding(.top, 14)
            }
        }
        .padding(20)
        .frame(maxWidth: .infinity, alignment: .leading)
        .cardStyle()
    }

    private var mealFilterChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                chip(title: "All", value: "")
                ForEach(CookFormat.meals, id: \.value) { meal in
                    chip(title: meal.label, value: meal.value)
                }
            }
        }
    }

    private func chip(title: String, value: String) -> some View {
        Button(title) {
            Task { await model.selectMealFilter(value) }
        }
        .buttonStyle(CookChipStyle(active: model.mealFilter == value))
    }

    private var emptyIdeas: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("No ideas yet")
                .font(.system(size: 14, weight: .bold))
                .foregroundStyle(Theme.inkSoft)
            Text("Add a few items to your kitchen or loosen your meal preferences to see recipe ideas.")
                .font(.system(size: 14))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            Button("Adjust preferences") {
                showPreferences = true
            }
            .buttonStyle(PillButtonStyle(kind: .ghost))
            .padding(.top, 2)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Theme.cardSoft)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder(
                    Theme.lineStrong,
                    style: StrokeStyle(lineWidth: 1.5, dash: [5, 4])
                )
        )
    }
}

private struct MealIdeaCard: View {
    let idea: MealIdea
    let isAdding: Bool
    let isAdded: Bool
    let onAddMissing: () -> Void

    @State private var showSteps = false

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            VStack(alignment: .leading, spacing: 4) {
                Text(idea.title)
                    .font(.system(size: 19, weight: .semibold, design: .serif))
                    .foregroundStyle(Theme.ink)
                    .fixedSize(horizontal: false, vertical: true)
                Text(CookFormat.ideaMeta(idea))
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(idea.description)
                .font(.system(size: 13))
                .foregroundStyle(Theme.inkSoft)
                .fixedSize(horizontal: false, vertical: true)

            detailLine(label: "Uses", value: CookFormat.usesSummary(idea))
            detailLine(label: "Missing", value: CookFormat.missingSummary(idea))
                .foregroundStyle(
                    idea.missingIngredients.isEmpty ? Theme.ok : Theme.inkSoft
                )

            DisclosureGroup(isExpanded: $showSteps) {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(idea.steps.enumerated()), id: \.offset) { index, step in
                        HStack(alignment: .top, spacing: 7) {
                            Text("\(index + 1).")
                                .font(.system(size: 13, weight: .bold))
                                .foregroundStyle(Theme.accentDark)
                            Text(step)
                                .font(.system(size: 13))
                                .foregroundStyle(Theme.inkSoft)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .padding(.top, 8)
            } label: {
                Text("How to make it")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(Theme.accentDark)
            }
            .tint(Theme.accent)

            actionRow
                .padding(.top, 2)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill(Color.white)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(Theme.line, lineWidth: 1)
        )
        .shadow(color: Theme.forest.opacity(0.03), radius: 4, x: 0, y: 2)
    }

    private func detailLine(label: String, value: String) -> some View {
        (Text("\(label): ").fontWeight(.bold) + Text(value))
            .font(.system(size: 13))
            .foregroundStyle(Theme.inkSoft)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private var actionRow: some View {
        if idea.missingIngredients.isEmpty || isAdded {
            Label(
                idea.missingIngredients.isEmpty ? "Ready to cook" : "Added to shopping",
                systemImage: "checkmark.circle.fill"
            )
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Theme.ok)
        } else {
            Button(action: onAddMissing) {
                HStack(spacing: 7) {
                    if isAdding {
                        ProgressView()
                            .tint(.white)
                    }
                    Text(isAdding ? "Adding…" : "Add missing to shopping")
                }
                .padding(.vertical, 2)
            }
            .buttonStyle(PillButtonStyle(kind: .primary))
            .disabled(isAdding)
        }
    }
}

private struct MealPreferencesSheet: View {
    let onSave: (MealPreferences) async -> String?

    @Environment(\.dismiss) private var dismiss
    @State private var diet: String
    @State private var selectedCuisines: Set<String>
    @State private var selectedMeals: Set<String>
    @State private var avoidText: String
    @State private var maxPrep: Int
    @State private var isSaving = false
    @State private var errorMessage: String?

    init(
        initial: MealPreferences,
        onSave: @escaping (MealPreferences) async -> String?
    ) {
        self.onSave = onSave
        _diet = State(initialValue: initial.diet)
        _selectedCuisines = State(initialValue: Set(initial.cuisines))
        _selectedMeals = State(initialValue: Set(initial.mealTypes))
        _avoidText = State(initialValue: initial.avoidIngredients.joined(separator: ", "))
        _maxPrep = State(initialValue: initial.maxPrepMinutes)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    if let errorMessage {
                        ErrorBanner(message: errorMessage)
                    }

                    section(title: "Diet style") {
                        Menu {
                            ForEach(CookFormat.diets, id: \.value) { option in
                                Button {
                                    diet = option.value
                                } label: {
                                    if diet == option.value {
                                        Label(option.label, systemImage: "checkmark")
                                    } else {
                                        Text(option.label)
                                    }
                                }
                            }
                        } label: {
                            selectorField(CookFormat.dietLabel(diet))
                        }
                    }

                    section(title: "Cuisines", caption: "Leave empty for any cuisine.") {
                        chipGroup(
                            options: CookFormat.cuisines,
                            selected: $selectedCuisines
                        )
                    }

                    section(
                        title: "Meals",
                        caption: selectedMeals.isEmpty
                            ? "Pick at least one meal."
                            : "Ideas will come from these meals."
                    ) {
                        chipGroup(
                            options: CookFormat.meals,
                            selected: $selectedMeals
                        )
                    }

                    section(title: "Max prep time") {
                        Menu {
                            ForEach(CookFormat.prepOptions, id: \.self) { minutes in
                                Button {
                                    maxPrep = minutes
                                } label: {
                                    if maxPrep == minutes {
                                        Label("\(minutes) minutes", systemImage: "checkmark")
                                    } else {
                                        Text("\(minutes) minutes")
                                    }
                                }
                            }
                        } label: {
                            selectorField("\(maxPrep) minutes")
                        }
                    }

                    section(title: "Avoid or allergies") {
                        TextField("e.g. peanuts, dairy, gluten", text: $avoidText)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .font(.system(size: 15, weight: .medium))
                            .foregroundStyle(Theme.ink)
                            .padding(.horizontal, 12)
                            .frame(height: 46)
                            .background(
                                RoundedRectangle(cornerRadius: 11, style: .continuous)
                                    .fill(.white)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 11, style: .continuous)
                                    .stroke(Theme.lineStrong, lineWidth: 1)
                            )
                    }

                    Text("Pantry staples like oil, salt, and spices are assumed. Always check labels for allergies.")
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(20)
            }
            .background(AppBackground())
            .navigationTitle("Meal preferences")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") {
                        dismiss()
                    }
                    .disabled(isSaving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(isSaving ? "Saving…" : "Save") {
                        Task { await save() }
                    }
                    .disabled(isSaving || selectedMeals.isEmpty)
                }
            }
            .tint(Theme.forest)
        }
    }

    private func section<Content: View>(
        title: String,
        caption: String? = nil,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(title)
                .font(.system(size: 13, weight: .bold))
                .foregroundStyle(Theme.inkSoft)
            content()
            if let caption {
                Text(caption)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.muted)
            }
        }
    }

    private func selectorField(_ title: String) -> some View {
        HStack {
            Text(title)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(Theme.ink)
            Spacer()
            Image(systemName: "chevron.up.chevron.down")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Theme.muted)
        }
        .padding(.horizontal, 12)
        .frame(height: 46)
        .background(
            RoundedRectangle(cornerRadius: 11, style: .continuous)
                .fill(.white)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 11, style: .continuous)
                .stroke(Theme.lineStrong, lineWidth: 1)
        )
    }

    private func chipGroup(
        options: [(value: String, label: String)],
        selected: Binding<Set<String>>
    ) -> some View {
        HStack(spacing: 8) {
            ForEach(options, id: \.value) { option in
                let active = selected.wrappedValue.contains(option.value)
                Button(option.label) {
                    if active {
                        selected.wrappedValue.remove(option.value)
                    } else {
                        selected.wrappedValue.insert(option.value)
                    }
                }
                .buttonStyle(CookChipStyle(active: active))
            }
        }
    }

    private func save() async {
        guard !isSaving, !selectedMeals.isEmpty else { return }
        isSaving = true
        errorMessage = nil
        defer { isSaving = false }

        var seen = Set<String>()
        let avoid = avoidText
            .split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
            .filter { !$0.isEmpty && seen.insert($0).inserted }
        let preferences = MealPreferences(
            diet: diet,
            cuisines: CookFormat.cuisines.map(\.value).filter(selectedCuisines.contains),
            mealTypes: CookFormat.meals.map(\.value).filter(selectedMeals.contains),
            avoidIngredients: avoid,
            maxPrepMinutes: maxPrep
        )
        if let result = await onSave(preferences) {
            errorMessage = result
        } else {
            dismiss()
        }
    }
}
