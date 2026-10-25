from app.cv.solve import Choice, Group, solve


def exp(overhead, *bullets):
    return Group("experience", overhead, [list(b) for b in bullets])


def proj(overhead, *bullets):
    return Group("project", overhead, [list(b) for b in bullets])


def full(cost, value):
    return [Choice(cost, value)]


def with_short(cost, value, short_cost, short_value):
    return [Choice(cost, value), Choice(short_cost, short_value)]


def test_takes_everything_when_it_fits():
    groups = [exp(20, full(12, 10), full(12, 5)), proj(30, full(12, 8))]
    sol = solve(groups, 200, max_projects=3)
    assert sol and sol.picks == [[0, 0], [0]] and sol.shown == [True, True]
    assert sol.cost == 20 + 24 + 30 + 12 and sol.value == 23


def test_drops_a_bullet_to_make_room_for_a_more_relevant_project():
    # 100 pt: the job's second bullet (worth 4) is traded for the project's bullet (worth 25).
    groups = [exp(20, full(12, 25), full(12, 4)), proj(40, full(12, 25))]
    sol = solve(groups, 90, max_projects=2)
    assert sol and sol.shown == [True, True]
    assert sol.picks == [[0, -1], [0]]


def test_drops_a_project_to_detail_the_job_when_the_job_is_worth_more():
    groups = [exp(20, full(12, 25), full(12, 20), full(12, 16)), proj(40, full(12, 3))]
    sol = solve(groups, 90, max_projects=2, min_projects=0)
    assert sol and sol.shown == [True, False]
    assert sol.picks == [[0, 0, 0], [-1]]


def test_a_shorter_wording_is_chosen_when_it_lets_one_more_bullet_fit():
    # Two 2-line bullets (24 pt) do not fit next to a third; their one-line versions do.
    bullets = [with_short(24, 10, 12, 7) for _ in range(3)]
    groups = [exp(20, *bullets)]
    sol = solve(groups, 20 + 24 + 12 + 12, max_projects=0)
    assert sol and sorted(sol.picks[0]) == [0, 1, 1]  # one in full, two shortened
    assert sol.value == 10 + 7 + 7  # better than two full bullets (20) or a lone one


def test_a_full_wording_wins_when_there_is_room():
    groups = [exp(20, with_short(24, 10, 12, 7))]
    sol = solve(groups, 100, max_projects=0)
    assert sol and sol.picks == [[0]]


def test_every_experience_keeps_a_bullet_even_if_it_is_worth_little():
    groups = [exp(20, full(12, 25)), exp(20, full(12, 1)), proj(20, full(12, 25))]
    sol = solve(groups, 20 + 12 + 20 + 12 + 20 + 12, max_projects=2)
    assert sol and sol.picks[0] == [0] and sol.picks[1] == [0] and sol.shown == [True, True, True]


def test_at_least_one_project_stays_unless_it_cannot():
    groups = [exp(20, full(12, 25)), proj(30, full(12, 1))]
    assert solve(groups, 100, max_projects=2, min_projects=1).shown == [True, True]
    # No room for a project: the floor is relaxed rather than failing.
    sol = solve(groups, 40, max_projects=2, min_projects=1)
    assert sol and sol.shown == [True, False]


def test_never_shows_more_projects_than_allowed():
    groups = [exp(10, full(10, 5))] + [proj(10, full(10, 20)) for _ in range(4)]
    sol = solve(groups, 1000, max_projects=2)
    assert sol and sum(sol.shown[1:]) == 2


def test_nothing_fits_returns_none():
    assert solve([exp(50, full(12, 5))], 40, max_projects=1) is None
    assert solve([exp(10, full(12, 5))], 0, max_projects=1) is None


def test_the_cost_never_exceeds_the_budget():
    groups = [
        exp(18.3, full(13.6, 9), full(25.6, 16), full(13.6, 4)),
        exp(18.3, full(25.6, 25), full(13.6, 9)),
        proj(30.1, full(13.6, 16), full(25.6, 9)),
        proj(30.1, full(13.6, 4), full(13.6, 4)),
    ]
    for budget in (60, 80, 100, 120, 150, 200):
        sol = solve(groups, budget, max_projects=2)
        if sol:
            assert sol.cost <= budget + 0.01
