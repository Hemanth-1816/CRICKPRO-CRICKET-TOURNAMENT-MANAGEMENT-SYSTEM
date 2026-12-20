

CREATE DATABASE IF NOT EXISTS crickpro_db;
USE crickpro_db;

CREATE TABLE users (
    user_id         INT AUTO_INCREMENT PRIMARY KEY,
    username        VARCHAR(30)  NOT NULL UNIQUE,
    email           VARCHAR(120) NOT NULL UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,
    reset_code      VARCHAR(10)  NULL,
    reset_code_expires_at DATETIME NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE admins (
    admin_id        INT AUTO_INCREMENT PRIMARY KEY,
    user_id         INT NOT NULL UNIQUE,        
    admin_name      VARCHAR(80) NOT NULL,
    email           VARCHAR(120) NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-
CREATE TABLE player_profiles (
    player_id       INT AUTO_INCREMENT PRIMARY KEY,
    user_id         INT NOT NULL UNIQUE,
    full_name       VARCHAR(80) NOT NULL,
    contact_num     VARCHAR(20) NULL,
    player_role     ENUM('batsman','bowler','allrounder','wicketkeeper') NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);


CREATE TABLE player_skills (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    player_id       INT NOT NULL,
    skill           VARCHAR(40) NOT NULL,   
    FOREIGN KEY (player_id) REFERENCES player_profiles(player_id) ON DELETE CASCADE,
    UNIQUE KEY uq_player_skill (player_id, skill)
);


CREATE TABLE tournaments (
    tournament_id   INT AUTO_INCREMENT PRIMARY KEY,
    name            VARCHAR(100) NOT NULL,
    num_teams       INT NOT NULL,
    overs_per_match INT NOT NULL,
    ball_type       ENUM('tennis','leather') NOT NULL,
    playoff_format  ENUM('top2_final_only','top3_one_semi','top4_two_semis') NULL,
    status          ENUM('setup','league_stage','playoffs','completed') DEFAULT 'setup',
    admin_id        INT NOT NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (admin_id) REFERENCES admins(admin_id)
);


CREATE TABLE teams (
    team_id         INT AUTO_INCREMENT PRIMARY KEY,
    tournament_id   INT NOT NULL,
    team_name       VARCHAR(80) NOT NULL,
    FOREIGN KEY (tournament_id) REFERENCES tournaments(tournament_id) ON DELETE CASCADE,
    UNIQUE KEY uq_team_per_tournament (tournament_id, team_name)
);



CREATE TABLE squads (
    squad_id        INT AUTO_INCREMENT PRIMARY KEY,
    team_id         INT NOT NULL,
    player_id       INT NOT NULL,
    tournament_id   INT NOT NULL,
    jersey_no       INT NULL,
    FOREIGN KEY (team_id) REFERENCES teams(team_id) ON DELETE CASCADE,
    FOREIGN KEY (player_id) REFERENCES player_profiles(player_id),
    FOREIGN KEY (tournament_id) REFERENCES tournaments(tournament_id),
    UNIQUE KEY uq_player_per_squad (team_id, player_id)
);


CREATE TABLE matches (
    match_id        INT AUTO_INCREMENT PRIMARY KEY,
    tournament_id   INT NULL,                  -- NULL allowed for standalone matches
    match_type      ENUM('league','semifinal','final','standalone') NOT NULL DEFAULT 'league',
    team1_id        INT NOT NULL,
    team2_id        INT NOT NULL,
    overs           INT NOT NULL,
    ball_type       ENUM('tennis','leather') NOT NULL,
    venue           VARCHAR(120) NULL,
    match_datetime  DATETIME NOT NULL,
    toss_winner_team_id INT NULL,
    toss_decision   ENUM('bat','bowl') NULL,
    status          ENUM('scheduled','live','completed') DEFAULT 'scheduled',
    is_locked       BOOLEAN DEFAULT FALSE,
    winner_team_id  INT NULL,
    result_note     VARCHAR(150) NULL,
    player_of_match_id INT NULL,
    super_over_of_match_id INT NULL,
    super_over_number INT NULL,
    FOREIGN KEY (tournament_id) REFERENCES tournaments(tournament_id),
    FOREIGN KEY (team1_id) REFERENCES teams(team_id),
    FOREIGN KEY (team2_id) REFERENCES teams(team_id),
    FOREIGN KEY (toss_winner_team_id) REFERENCES teams(team_id),
    FOREIGN KEY (winner_team_id) REFERENCES teams(team_id),
    FOREIGN KEY (player_of_match_id) REFERENCES player_profiles(player_id),
    FOREIGN KEY (super_over_of_match_id) REFERENCES matches(match_id) ON DELETE CASCADE,
    UNIQUE KEY uq_super_over_attempt (super_over_of_match_id, super_over_number)
);

CREATE TABLE match_squad (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    match_id        INT NOT NULL,
    team_id         INT NOT NULL,
    player_id       INT NOT NULL,
    is_playing_xi   BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE CASCADE,
    FOREIGN KEY (team_id) REFERENCES teams(team_id),
    FOREIGN KEY (player_id) REFERENCES player_profiles(player_id),
    UNIQUE KEY uq_player_per_match (match_id, player_id)
);


CREATE TABLE innings (
    innings_id      INT AUTO_INCREMENT PRIMARY KEY,
    match_id        INT NOT NULL,
    innings_number  TINYINT NOT NULL,          -- 1 or 2 (partial key)
    batting_team_id INT NOT NULL,
    bowling_team_id INT NOT NULL,
    total_runs      INT DEFAULT 0,
    total_wickets   INT DEFAULT 0,
    overs_played    DECIMAL(4,1) DEFAULT 0.0,
    FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE CASCADE,
    FOREIGN KEY (batting_team_id) REFERENCES teams(team_id),
    FOREIGN KEY (bowling_team_id) REFERENCES teams(team_id),
    UNIQUE KEY uq_innings_per_match (match_id, innings_number)
);

CREATE TABLE deliveries (
    delivery_id     INT AUTO_INCREMENT PRIMARY KEY,
    innings_id      INT NOT NULL,
    over_number     INT NOT NULL,
    ball_number     INT NOT NULL,
    batsman_id      INT NOT NULL,
    non_striker_id  INT NOT NULL,
    bowler_id       INT NOT NULL,
    runs_batter     INT NOT NULL DEFAULT 0,
    extra_type      ENUM('none','wide','noball','bye','legbye') DEFAULT 'none',
    extra_runs      INT NOT NULL DEFAULT 0,
    is_wicket       BOOLEAN NOT NULL DEFAULT FALSE,
    wicket_type     ENUM('bowled','caught','lbw','runout','stumped','hitwicket','retired_hurt') NULL,
    dismissed_player_id INT NULL,
    fielder_id      INT NULL,
    commentary_text VARCHAR(255) NULL,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (innings_id) REFERENCES innings(innings_id) ON DELETE CASCADE,
    FOREIGN KEY (batsman_id) REFERENCES player_profiles(player_id),
    FOREIGN KEY (non_striker_id) REFERENCES player_profiles(player_id),
    FOREIGN KEY (bowler_id) REFERENCES player_profiles(player_id),
    FOREIGN KEY (dismissed_player_id) REFERENCES player_profiles(player_id),
    FOREIGN KEY (fielder_id) REFERENCES player_profiles(player_id)
);


CREATE TABLE points_table (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    tournament_id   INT NOT NULL,
    team_id         INT NOT NULL,
    played          INT DEFAULT 0,
    won             INT DEFAULT 0,
    lost            INT DEFAULT 0,
    tied            INT DEFAULT 0,
    no_result       INT DEFAULT 0,
    points          INT DEFAULT 0,
    runs_scored     INT DEFAULT 0,
    overs_faced     DECIMAL(6,1) DEFAULT 0.0,
    runs_conceded   INT DEFAULT 0,
    overs_bowled    DECIMAL(6,1) DEFAULT 0.0,
    net_run_rate    DECIMAL(6,3) DEFAULT 0.000,
    FOREIGN KEY (tournament_id) REFERENCES tournaments(tournament_id) ON DELETE CASCADE,
    FOREIGN KEY (team_id) REFERENCES teams(team_id),
    UNIQUE KEY uq_team_points (tournament_id, team_id)
);

CREATE VIEW v_batting_stats AS
SELECT
    p.player_id, p.full_name,
    COUNT(DISTINCT d.innings_id) AS innings_batted,
    SUM(d.runs_batter) AS runs,
    SUM(CASE WHEN d.extra_type <> 'wide' THEN 1 ELSE 0 END) AS balls_faced,
    SUM(CASE WHEN d.runs_batter = 4 THEN 1 ELSE 0 END) AS fours,
    SUM(CASE WHEN d.runs_batter = 6 THEN 1 ELSE 0 END) AS sixes,
    ROUND(SUM(d.runs_batter) / NULLIF(SUM(CASE WHEN d.extra_type <> 'wide' THEN 1 ELSE 0 END),0) * 100, 2) AS strike_rate
FROM player_profiles p
JOIN deliveries d ON d.batsman_id = p.player_id
GROUP BY p.player_id, p.full_name;

CREATE VIEW v_bowling_stats AS
SELECT
    p.player_id, p.full_name,
    COUNT(DISTINCT CONCAT(d.innings_id,'-',d.over_number)) AS overs_bowled,
    SUM(d.runs_batter + d.extra_runs) AS runs_conceded,
    SUM(CASE WHEN d.is_wicket AND d.wicket_type <> 'runout' THEN 1 ELSE 0 END) AS wickets,
    ROUND(SUM(d.runs_batter + d.extra_runs) / NULLIF(COUNT(DISTINCT CONCAT(d.innings_id,'-',d.over_number)),0), 2) AS economy
FROM player_profiles p
JOIN deliveries d ON d.bowler_id = p.player_id
GROUP BY p.player_id, p.full_name;

CREATE VIEW v_fielding_stats AS
SELECT
    p.player_id, p.full_name,
    SUM(CASE WHEN d.wicket_type = 'caught' THEN 1 ELSE 0 END) AS catches,
    SUM(CASE WHEN d.wicket_type = 'stumped' THEN 1 ELSE 0 END) AS stumpings,
    SUM(CASE WHEN d.wicket_type = 'runout' THEN 1 ELSE 0 END) AS runouts_involved
FROM player_profiles p
LEFT JOIN deliveries d ON d.fielder_id = p.player_id
GROUP BY p.player_id, p.full_name;