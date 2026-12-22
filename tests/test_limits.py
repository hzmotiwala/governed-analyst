from analyst.limits import DailyBudget


def test_stops_after_the_daily_question_count():
    budget = DailyBudget(dollars=1, questions=2)
    assert [budget.try_start() for _ in range(3)] == [True, True, False]


def test_stops_once_the_money_is_spent():
    budget = DailyBudget(dollars=1, questions=100)
    assert budget.try_start()
    budget.add_cost(1.0)
    assert not budget.try_start()


def test_resets_the_next_day():
    budget = DailyBudget(dollars=1, questions=1)
    assert budget.try_start()
    budget._day = budget._day.replace(year=2000)
    assert budget.try_start()
