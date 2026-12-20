def overs_to_balls(overs):
    whole = int(overs)
    balls = round((overs - whole) * 10)  # e.g. 18.4 -> 4 balls
    return whole * 6 + balls


def calc_nrr(runs_scored, overs_faced, runs_conceded, overs_bowled):
    """ICC Net Run Rate: (runs/overs faced) - (runs conceded/overs bowled)"""
    balls_faced = overs_to_balls(float(overs_faced))
    balls_bowled = overs_to_balls(float(overs_bowled))
    if balls_faced == 0 or balls_bowled == 0:
        return 0.0
    run_rate_for = runs_scored / (balls_faced / 6)
    run_rate_against = runs_conceded / (balls_bowled / 6)
    return round(run_rate_for - run_rate_against, 3)