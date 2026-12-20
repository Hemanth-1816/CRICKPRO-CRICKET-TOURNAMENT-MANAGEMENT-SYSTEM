def build_commentary(d):
    """Builds ball-by-ball commentary straight from the delivery data already
    entered for the scorecard, so commentary and score can never disagree."""
    B = d.get('batsman_name')
    BW = d.get('bowler_name')

    if d.get('is_wicket'):
        wicket_type = d.get('wicket_type')
        dismissed = d.get('dismissed_name')
        fielder = d.get('fielder_name') or 'fielder'
        if wicket_type == 'bowled':
            return f"{BW} strikes! {dismissed} is BOWLED! \U0001F534"
        if wicket_type == 'caught':
            return f"OUT! {dismissed} c. {fielder} b. {BW} \U0001F534"
        if wicket_type == 'lbw':
            return f"{BW} traps {dismissed} in front \u2014 LBW! \U0001F534"
        if wicket_type == 'runout':
            runs = d.get('runs_batter', 0)
            if runs:
                run_text = f"{runs} run{'s' if runs != 1 else ''}"
                return f"The batting side scores {run_text}, but {dismissed} is RUN OUT ({fielder}) \U0001F534"
            return f"Direct hit! {dismissed} is RUN OUT ({fielder}) \U0001F534"
        if wicket_type == 'stumped':
            return f"Quick hands! {dismissed} STUMPED by {fielder} off {BW} \U0001F534"
        if wicket_type == 'hitwicket':
            return f"{dismissed} has hit his own wicket! Unlucky. \U0001F534"
        if wicket_type == 'retired_hurt':
            runs = d.get('runs_batter', 0)
            if runs:
                return f"{B} scores {runs} run{'s' if runs != 1 else ''} and retires hurt."
            return f"{dismissed} retires hurt."
        return f"WICKET! {dismissed} departs off {BW}. \U0001F534"

    extra_type = d.get('extra_type', 'none')
    if extra_type == 'wide':
        return f"{BW} strays down leg \u2014 wide ball."
    if extra_type == 'noball':
        return f"No ball called against {BW}! Free hit coming up."
    if extra_type == 'bye':
        return f"Byes taken as {B} lets it through."
    if extra_type == 'legbye':
        return f"Leg byes, off the pads of {B}."

    runs = d.get('runs_batter', 0)
    if runs == 6:
        return f"{B} smashes {BW} for a SIX! \U0001F389"
    if runs == 4:
        return f"{B} finds the gap off {BW} \u2014 FOUR! \U0001F3CF"
    if runs == 0:
        return f"{BW} to {B}, no run."
    return f"{B} works it away for {runs} run{'s' if runs > 1 else ''}."