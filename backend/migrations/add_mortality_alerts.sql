-- Mortality cluster alerts (decision 0021): one new table, nothing existing changes.
-- Startup create_all() creates it too; this file is for applying/inspecting on dev-ai first.
-- Generated from backend/models/mortality.py (MortalityAlert). Repeatable (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS mortality_alerts (
	id SERIAL NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	location_id INTEGER NOT NULL, 
	species VARCHAR(10) NOT NULL, 
	status VARCHAR(14) NOT NULL, 
	window_start DATE NOT NULL, 
	window_end DATE NOT NULL, 
	event_ids JSON NOT NULL, 
	head INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now(), 
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now(), 
	acknowledged_at TIMESTAMP WITH TIME ZONE, 
	acknowledged_by INTEGER, 
	note TEXT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(location_id) REFERENCES locations (id), 
	FOREIGN KEY(acknowledged_by) REFERENCES users (id)
);
CREATE INDEX IF NOT EXISTS ix_mortality_alerts_farm_species_status ON mortality_alerts (location_id, species, status);
