-- Описывает полную схему PostgreSQL для явного создания новой пустой БД.
-- Complete schema for a new empty PostgreSQL database; API startup never applies DDL.

CREATE TABLE demo_seed_runs (
	name VARCHAR(100) NOT NULL, 
	seed INTEGER NOT NULL, 
	dt TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (name)
);

CREATE TABLE groups (
	id SERIAL NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX uq_groups_name ON groups (name);

CREATE TABLE tags (
	id SERIAL NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX uq_tags_name ON tags (name);

CREATE TABLE users (
	id SERIAL NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	hash VARCHAR(1024) NOT NULL, 
	is_admin BOOLEAN NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_users_name ON users (name);

CREATE UNIQUE INDEX uq_users_name ON users (name);

CREATE TABLE groups_users (
	group_id INTEGER NOT NULL, 
	user_id INTEGER NOT NULL, 
	PRIMARY KEY (group_id, user_id), 
	FOREIGN KEY(group_id) REFERENCES groups (id) ON DELETE CASCADE, 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_groups_users_user_id ON groups_users (user_id);

CREATE TABLE store_selectors (
	id SERIAL NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	group_id INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(group_id) REFERENCES groups (id)
);

CREATE INDEX ix_store_selectors_group_id ON store_selectors (group_id);

CREATE UNIQUE INDEX uq_store_selectors_name ON store_selectors (name);

CREATE TABLE rules_lists (
	id SERIAL NOT NULL,
	name TEXT NOT NULL,
	group_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(group_id) REFERENCES groups (id)
);

CREATE INDEX ix_rules_lists_group_id ON rules_lists (group_id);

CREATE TABLE stores (
	id SERIAL NOT NULL, 
	address VARCHAR(1024) NOT NULL, 
	group_id INTEGER NOT NULL, 
	rules_list_id INTEGER,
	PRIMARY KEY (id), 
	FOREIGN KEY(group_id) REFERENCES groups (id),
	FOREIGN KEY(rules_list_id) REFERENCES rules_lists (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX uq_stores_address ON stores (address);

CREATE INDEX ix_stores_group_id ON stores (group_id);

CREATE INDEX ix_stores_rules_list_id ON stores (rules_list_id);

CREATE TABLE tasks (
	id SERIAL NOT NULL, 
	dt_create TIMESTAMP WITH TIME ZONE NOT NULL, 
	dt_lastupdate TIMESTAMP WITH TIME ZONE NOT NULL, 
	type VARCHAR(100) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	group_id INTEGER NOT NULL, 
	created_by_user_id INTEGER, 
	dt_published TIMESTAMP WITH TIME ZONE, 
	publish_error TEXT, 
	result JSONB, 
	error TEXT, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_tasks_status CHECK (status IN ('created', 'failed', 'successful')), 
	FOREIGN KEY(group_id) REFERENCES groups (id), 
	FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_tasks_created_by_user_id ON tasks (created_by_user_id);

CREATE INDEX ix_tasks_group_id ON tasks (group_id);

CREATE INDEX ix_tasks_status ON tasks (status);

CREATE INDEX ix_tasks_type ON tasks (type);

CREATE TABLE import_sources (
	id SERIAL NOT NULL, 
	dt TIMESTAMP WITH TIME ZONE NOT NULL, 
	filename VARCHAR(255) NOT NULL, 
	type VARCHAR(100), 
	task_id INTEGER, 
	imported_at TIMESTAMP WITH TIME ZONE, 
	row_count INTEGER DEFAULT 0 NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_import_sources_row_count CHECK (row_count >= 0), 
	FOREIGN KEY(task_id) REFERENCES tasks (id)
);

CREATE INDEX ix_import_sources_dt ON import_sources (dt);

CREATE UNIQUE INDEX uq_import_sources_filename ON import_sources (filename);

CREATE UNIQUE INDEX uq_import_sources_task_id ON import_sources (task_id);

CREATE TABLE products (
	id SERIAL NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	group_id INTEGER NOT NULL, 
	store_selector_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(group_id) REFERENCES groups (id), 
	FOREIGN KEY(store_selector_id) REFERENCES store_selectors (id)
);

CREATE INDEX ix_products_group_id ON products (group_id);

CREATE UNIQUE INDEX uq_products_name ON products (name);

CREATE INDEX ix_products_store_selector_id ON products (store_selector_id);

CREATE TABLE salesmen (
	id SERIAL NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	group_id INTEGER NOT NULL, 
	store_selector_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(group_id) REFERENCES groups (id), 
	FOREIGN KEY(store_selector_id) REFERENCES store_selectors (id)
);

CREATE INDEX ix_salesmen_group_id ON salesmen (group_id);

CREATE UNIQUE INDEX uq_salesmen_name ON salesmen (name);

CREATE INDEX ix_salesmen_store_selector_id ON salesmen (store_selector_id);

CREATE TABLE stores_store_selectors (
	store_id INTEGER NOT NULL, 
	store_selector_id INTEGER NOT NULL, 
	PRIMARY KEY (store_id, store_selector_id), 
	FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE CASCADE, 
	FOREIGN KEY(store_selector_id) REFERENCES store_selectors (id) ON DELETE CASCADE
);

CREATE INDEX ix_stores_store_selectors_store_selector_id ON stores_store_selectors (store_selector_id);

CREATE TABLE stores_tags (
	store_id INTEGER NOT NULL, 
	tag_id INTEGER NOT NULL, 
	PRIMARY KEY (store_id, tag_id), 
	FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE CASCADE, 
	FOREIGN KEY(tag_id) REFERENCES tags (id) ON DELETE CASCADE
);

CREATE INDEX ix_stores_tags_tag_id ON stores_tags (tag_id);

CREATE TABLE stores_tasks (
	store_id INTEGER NOT NULL, 
	task_id INTEGER NOT NULL, 
	PRIMARY KEY (store_id, task_id), 
	FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE CASCADE, 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE
);

CREATE INDEX ix_stores_tasks_task_id ON stores_tasks (task_id);

CREATE TABLE achievements (
	id SERIAL NOT NULL, 
	salesman_id INTEGER NOT NULL, 
	description TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(salesman_id) REFERENCES salesmen (id)
);

CREATE INDEX ix_achievements_salesman_id ON achievements (salesman_id);

CREATE TABLE products_tags (
	product_id INTEGER NOT NULL, 
	tag_id INTEGER NOT NULL, 
	PRIMARY KEY (product_id, tag_id), 
	FOREIGN KEY(product_id) REFERENCES products (id) ON DELETE CASCADE, 
	FOREIGN KEY(tag_id) REFERENCES tags (id) ON DELETE CASCADE
);

CREATE INDEX ix_products_tags_tag_id ON products_tags (tag_id);

CREATE TABLE products_tasks (
	product_id INTEGER NOT NULL, 
	task_id INTEGER NOT NULL, 
	PRIMARY KEY (product_id, task_id), 
	FOREIGN KEY(product_id) REFERENCES products (id) ON DELETE CASCADE, 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE
);

CREATE INDEX ix_products_tasks_task_id ON products_tasks (task_id);

CREATE TABLE rules (
	id SERIAL NOT NULL, 
	rules_list_id INTEGER NOT NULL, 
	rule TEXT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(rules_list_id) REFERENCES rules_lists (id) ON DELETE CASCADE
);

CREATE INDEX ix_rules_rules_list_id ON rules (rules_list_id);

CREATE TABLE sales (
	id SERIAL NOT NULL, 
	dt TIMESTAMP WITH TIME ZONE NOT NULL, 
	group_id INTEGER NOT NULL, 
	product_id INTEGER NOT NULL, 
	import_source_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(group_id) REFERENCES groups (id), 
	FOREIGN KEY(product_id) REFERENCES products (id), 
	FOREIGN KEY(import_source_id) REFERENCES import_sources (id)
);

CREATE INDEX ix_sales_dt ON sales (dt);

CREATE INDEX ix_sales_group_id ON sales (group_id);

CREATE INDEX ix_sales_import_source_id ON sales (import_source_id);

CREATE INDEX ix_sales_product_id ON sales (product_id);

CREATE TABLE salesmen_tags (
	salesman_id INTEGER NOT NULL, 
	tag_id INTEGER NOT NULL, 
	PRIMARY KEY (salesman_id, tag_id), 
	FOREIGN KEY(salesman_id) REFERENCES salesmen (id) ON DELETE CASCADE, 
	FOREIGN KEY(tag_id) REFERENCES tags (id) ON DELETE CASCADE
);

CREATE INDEX ix_salesmen_tags_tag_id ON salesmen_tags (tag_id);

CREATE TABLE salesmen_tasks (
	salesman_id INTEGER NOT NULL, 
	task_id INTEGER NOT NULL, 
	PRIMARY KEY (salesman_id, task_id), 
	FOREIGN KEY(salesman_id) REFERENCES salesmen (id) ON DELETE CASCADE, 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE
);

CREATE INDEX ix_salesmen_tasks_task_id ON salesmen_tasks (task_id);

CREATE TABLE sales_stores (
	sale_id INTEGER NOT NULL, 
	store_id INTEGER NOT NULL, 
	PRIMARY KEY (sale_id, store_id), 
	FOREIGN KEY(sale_id) REFERENCES sales (id) ON DELETE CASCADE, 
	FOREIGN KEY(store_id) REFERENCES stores (id) ON DELETE CASCADE
);

CREATE INDEX ix_sales_stores_store_id ON sales_stores (store_id);

CREATE TABLE sales_tags (
	sale_id INTEGER NOT NULL, 
	tag_id INTEGER NOT NULL, 
	PRIMARY KEY (sale_id, tag_id), 
	FOREIGN KEY(sale_id) REFERENCES sales (id) ON DELETE CASCADE, 
	FOREIGN KEY(tag_id) REFERENCES tags (id) ON DELETE CASCADE
);

CREATE INDEX ix_sales_tags_tag_id ON sales_tags (tag_id);

CREATE TABLE sales_tasks (
	sale_id INTEGER NOT NULL, 
	task_id INTEGER NOT NULL, 
	PRIMARY KEY (sale_id, task_id), 
	FOREIGN KEY(sale_id) REFERENCES sales (id) ON DELETE CASCADE, 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE
);

CREATE INDEX ix_sales_tasks_task_id ON sales_tasks (task_id);
