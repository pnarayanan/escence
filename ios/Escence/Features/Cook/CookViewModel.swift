import Foundation

enum CookFormat {
    static let diets: [(value: String, label: String)] = [
        ("any", "Any diet"),
        ("vegetarian", "Vegetarian"),
        ("vegan", "Vegan"),
        ("mediterranean", "Mediterranean"),
        ("high_protein", "High protein"),
        ("light", "Light"),
    ]

    static let cuisines: [(value: String, label: String)] = [
        ("indian", "Indian"),
        ("mediterranean", "Mediterranean"),
        ("american", "American"),
    ]

    static let meals: [(value: String, label: String)] = [
        ("breakfast", "Breakfast"),
        ("lunch", "Lunch"),
        ("dinner", "Dinner"),
    ]

    static let prepOptions = [15, 30, 45, 60]

    static func dietLabel(_ value: String) -> String {
        diets.first(where: { $0.value == value })?.label ?? TodayFormat.displayName(value)
    }

    static func cuisineLabel(_ value: String) -> String {
        cuisines.first(where: { $0.value == value })?.label ?? TodayFormat.displayName(value)
    }

    static func mealLabel(_ value: String) -> String {
        meals.first(where: { $0.value == value })?.label ?? TodayFormat.displayName(value)
    }

    static func preferencesSummary(_ preferences: MealPreferences) -> String {
        var parts = [dietLabel(preferences.diet)]
        if preferences.cuisines.isEmpty {
            parts.append("Any cuisine")
        } else {
            parts.append(preferences.cuisines.map(cuisineLabel).joined(separator: ", "))
        }
        if !preferences.mealTypes.isEmpty {
            parts.append(preferences.mealTypes.map(mealLabel).joined(separator: ", "))
        }
        parts.append("up to \(preferences.maxPrepMinutes) min")
        if !preferences.avoidIngredients.isEmpty {
            parts.append("avoiding \(preferences.avoidIngredients.joined(separator: ", "))")
        }
        return parts.joined(separator: " · ")
    }

    static func expiryLabel(_ days: Int?) -> String {
        guard let days else { return "" }
        if days <= 0 {
            return "use today"
        }
        if days == 1 {
            return "use soon"
        }
        return "in \(days) days"
    }

    static func usesSummary(_ idea: MealIdea) -> String {
        guard !idea.uses.isEmpty else { return "Nothing from your kitchen yet" }
        return idea.uses.map { use in
            let expiry = expiryLabel(use.daysUntilExpiry)
            let name = TodayFormat.displayName(use.ingredient)
            return expiry.isEmpty ? name : "\(name) (\(expiry))"
        }
        .joined(separator: ", ")
    }

    static func missingSummary(_ idea: MealIdea) -> String {
        guard !idea.missingIngredients.isEmpty else { return "Nothing missing" }
        return idea.missingIngredients.map(TodayFormat.displayName).joined(separator: ", ")
    }

    static func ideaMeta(_ idea: MealIdea) -> String {
        var parts = ["\(idea.prepMinutes) min"]
        parts.append(contentsOf: idea.cuisines.map(cuisineLabel))
        var tags = idea.dietTags
        if tags.contains("vegetarian") && tags.count > 1 {
            tags.removeAll { $0 == "vegetarian" }
        }
        parts.append(contentsOf: tags.prefix(2).map(dietLabel))
        return parts.joined(separator: " · ")
    }
}

@MainActor
final class CookViewModel: ObservableObject {
    @Published private(set) var preferences: MealPreferences = .defaults
    @Published private(set) var ideas: [MealIdea] = []
    @Published private(set) var hasLoaded = false
    @Published private(set) var isLoading = false
    @Published private(set) var loadError: String?
    @Published private(set) var actionError: String?
    @Published private(set) var mealFilter = ""
    @Published private(set) var addingRecipeIDs: Set<String> = []
    @Published private(set) var addedRecipeIDs: Set<String> = []

    private let api: any MealAPI
    private let token: String
    private let onUnauthorized: @MainActor () -> Void
    private var loadGeneration = 0

    init(
        api: any MealAPI,
        token: String,
        onUnauthorized: @escaping @MainActor () -> Void
    ) {
        self.api = api
        self.token = token
        self.onUnauthorized = onUnauthorized
    }

    func loadIfNeeded() async {
        guard !hasLoaded, !isLoading else { return }
        await load()
    }

    func load() async {
        loadGeneration += 1
        let generation = loadGeneration
        isLoading = true
        defer {
            if generation == loadGeneration {
                isLoading = false
            }
        }
        do {
            let filter = mealFilter.isEmpty ? nil : mealFilter
            async let preferencesRequest = api.mealPreferences(token: token)
            async let ideasRequest = api.mealIdeas(token: token, meal: filter, limit: 3)
            let (fetchedPreferences, fetchedIdeas) = try await (
                preferencesRequest,
                ideasRequest
            )
            guard generation == loadGeneration else { return }
            preferences = fetchedPreferences
            ideas = fetchedIdeas
            hasLoaded = true
            loadError = nil
            actionError = nil
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            guard generation == loadGeneration else { return }
            if hasLoaded {
                actionError = error.localizedDescription
            } else {
                loadError = error.localizedDescription
            }
        }
    }

    func selectMealFilter(_ value: String) async {
        guard value != mealFilter else { return }
        mealFilter = value
        await loadIdeas()
    }

    private func loadIdeas() async {
        loadGeneration += 1
        let generation = loadGeneration
        isLoading = true
        defer {
            if generation == loadGeneration {
                isLoading = false
            }
        }
        do {
            let filter = mealFilter.isEmpty ? nil : mealFilter
            let fetched = try await api.mealIdeas(token: token, meal: filter, limit: 3)
            guard generation == loadGeneration else { return }
            ideas = fetched
            actionError = nil
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            guard generation == loadGeneration else { return }
            actionError = error.localizedDescription
        }
    }

    /// Returns an error message for the preferences sheet, or nil on success.
    func savePreferences(_ updated: MealPreferences) async -> String? {
        guard !isLoading else { return "Please wait for the current ideas to finish loading." }
        do {
            let saved = try await api.updateMealPreferences(
                token: token,
                preferences: updated
            )
            preferences = saved
            addedRecipeIDs = []
            await loadIdeas()
            return nil
        } catch is CancellationError {
            return nil
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
            return "Sign in required."
        } catch {
            return error.localizedDescription
        }
    }

    func addMissing(for idea: MealIdea) async {
        guard !addingRecipeIDs.contains(idea.recipeId) else { return }
        addingRecipeIDs.insert(idea.recipeId)
        defer { addingRecipeIDs.remove(idea.recipeId) }
        do {
            _ = try await api.addMissingRecipeIngredients(
                token: token,
                recipeID: idea.recipeId
            )
            addedRecipeIDs.insert(idea.recipeId)
            actionError = nil
        } catch is CancellationError {
            return
        } catch let error as APIError where error.isUnauthorized {
            onUnauthorized()
        } catch {
            actionError = error.localizedDescription
        }
    }

    func isAdding(_ idea: MealIdea) -> Bool {
        addingRecipeIDs.contains(idea.recipeId)
    }

    func isAdded(_ idea: MealIdea) -> Bool {
        addedRecipeIDs.contains(idea.recipeId)
    }

    func clearActionError() {
        actionError = nil
    }
}
