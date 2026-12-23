-- Death reviews (decision 0020): new tables only, nothing existing changes.
-- Startup create_all() creates these too; this file is for applying/inspecting on dev-ai first.
-- Generated from backend/models/death_reviews.py. Repeatable (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS people (
	id SERIAL NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	role VARCHAR(10) NOT NULL, 
	farm_id INTEGER, 
	phone VARCHAR(50), 
	active BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE, 
	updated_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(farm_id) REFERENCES locations (id)
);
CREATE INDEX IF NOT EXISTS ix_people_id ON people (id);

CREATE TABLE IF NOT EXISTS death_reviews (
	id SERIAL NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	due_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	submitted_at TIMESTAMP WITH TIME ZONE, 
	submitted_by INTEGER, 
	confirmed_cause_id INTEGER, 
	confirmed_cause TEXT, 
	cause_source VARCHAR(12), 
	confidence VARCHAR(10), 
	cause_group VARCHAR(12), 
	first_sick_date DATE, 
	signs JSONB, 
	signs_notes TEXT, 
	bcs_before NUMERIC(3, 1), 
	weight_before NUMERIC(7, 2), 
	vet_called BOOLEAN, 
	treated_by_person_id INTEGER, 
	circumstances TEXT, 
	others_sick BOOLEAN, 
	preventable VARCHAR(6), 
	prevention_notes TEXT, 
	locked BOOLEAN NOT NULL, 
	created_by INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE, 
	updated_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(submitted_by) REFERENCES users (id), 
	FOREIGN KEY(confirmed_cause_id) REFERENCES death_causes (id), 
	FOREIGN KEY(treated_by_person_id) REFERENCES people (id), 
	FOREIGN KEY(created_by) REFERENCES users (id)
);
CREATE INDEX IF NOT EXISTS ix_death_reviews_id ON death_reviews (id);
CREATE INDEX IF NOT EXISTS ix_death_reviews_status_due ON death_reviews (status, due_at);

CREATE TABLE IF NOT EXISTS death_review_deaths (
	id SERIAL NOT NULL, 
	review_id INTEGER NOT NULL, 
	event_id INTEGER, 
	animal_id INTEGER, 
	cycle_id INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(review_id) REFERENCES death_reviews (id) ON DELETE CASCADE, 
	FOREIGN KEY(event_id) REFERENCES events (id), 
	FOREIGN KEY(animal_id) REFERENCES animals (id)
);
CREATE INDEX IF NOT EXISTS ix_death_review_deaths_animal_id ON death_review_deaths (animal_id);
CREATE INDEX IF NOT EXISTS ix_death_review_deaths_cycle_id ON death_review_deaths (cycle_id);
CREATE INDEX IF NOT EXISTS ix_death_review_deaths_event_id ON death_review_deaths (event_id);
CREATE INDEX IF NOT EXISTS ix_death_review_deaths_id ON death_review_deaths (id);
CREATE INDEX IF NOT EXISTS ix_death_review_deaths_review_id ON death_review_deaths (review_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_death_review_deaths_animal ON death_review_deaths (event_id, animal_id) WHERE animal_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_death_review_deaths_cycle ON death_review_deaths (cycle_id) WHERE cycle_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_death_review_deaths_untagged ON death_review_deaths (event_id) WHERE animal_id IS NULL AND event_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS death_review_treatments (
	id SERIAL NOT NULL, 
	review_id INTEGER NOT NULL, 
	drug VARCHAR(255) NOT NULL, 
	dose VARCHAR(100), 
	route VARCHAR(50), 
	treatment_date DATE, 
	person_id INTEGER, 
	source VARCHAR(12) NOT NULL, 
	source_ref VARCHAR(50), 
	PRIMARY KEY (id), 
	FOREIGN KEY(review_id) REFERENCES death_reviews (id) ON DELETE CASCADE, 
	FOREIGN KEY(person_id) REFERENCES people (id)
);
CREATE INDEX IF NOT EXISTS ix_death_review_treatments_id ON death_review_treatments (id);
CREATE INDEX IF NOT EXISTS ix_death_review_treatments_review_id ON death_review_treatments (review_id);

CREATE TABLE IF NOT EXISTS death_review_actions (
	id SERIAL NOT NULL, 
	review_id INTEGER NOT NULL, 
	action TEXT NOT NULL, 
	owner_person_id INTEGER, 
	due_date DATE, 
	status VARCHAR(8) NOT NULL, 
	closed_at TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(review_id) REFERENCES death_reviews (id) ON DELETE CASCADE, 
	FOREIGN KEY(owner_person_id) REFERENCES people (id)
);
CREATE INDEX IF NOT EXISTS ix_death_review_actions_id ON death_review_actions (id);
CREATE INDEX IF NOT EXISTS ix_death_review_actions_review_id ON death_review_actions (review_id);

CREATE TABLE IF NOT EXISTS death_review_files (
	id SERIAL NOT NULL, 
	review_id INTEGER NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	gcs_path VARCHAR(500) NOT NULL, 
	content_type VARCHAR(100), 
	caption VARCHAR(255), 
	uploaded_by INTEGER, 
	uploaded_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(review_id) REFERENCES death_reviews (id) ON DELETE CASCADE, 
	FOREIGN KEY(uploaded_by) REFERENCES users (id)
);
CREATE INDEX IF NOT EXISTS ix_death_review_files_id ON death_review_files (id);
CREATE INDEX IF NOT EXISTS ix_death_review_files_review_id ON death_review_files (review_id);

CREATE TABLE IF NOT EXISTS death_review_changes (
	id SERIAL NOT NULL, 
	review_id INTEGER NOT NULL, 
	changed_by INTEGER, 
	changed_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	action VARCHAR(20) NOT NULL, 
	reason TEXT, 
	before JSON, 
	after JSON, 
	PRIMARY KEY (id), 
	FOREIGN KEY(changed_by) REFERENCES users (id)
);
CREATE INDEX IF NOT EXISTS ix_death_review_changes_id ON death_review_changes (id);
CREATE INDEX IF NOT EXISTS ix_death_review_changes_review_id ON death_review_changes (review_id);
