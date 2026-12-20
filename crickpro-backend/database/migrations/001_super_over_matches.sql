ALTER TABLE matches
    ADD COLUMN super_over_of_match_id INT NULL,
    ADD COLUMN super_over_number INT NULL,
    ADD CONSTRAINT fk_matches_super_over_parent
        FOREIGN KEY (super_over_of_match_id) REFERENCES matches(match_id) ON DELETE CASCADE,
    ADD UNIQUE KEY uq_super_over_attempt (super_over_of_match_id, super_over_number);
