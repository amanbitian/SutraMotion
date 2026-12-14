PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE, role TEXT NOT NULL CHECK(role IN ('owner','producer','reviewer','viewer')), password_hash TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, csrf_token TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ideas(id INTEGER PRIMARY KEY, title TEXT NOT NULL, hook TEXT NOT NULL DEFAULT '', formats TEXT NOT NULL DEFAULT '[]', audience TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'inbox', owner_id INTEGER, project_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS votes(idea_id INTEGER NOT NULL REFERENCES ideas(id) ON DELETE CASCADE, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, PRIMARY KEY(idea_id,user_id));
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, title TEXT NOT NULL, path TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL, formats TEXT NOT NULL, class TEXT NOT NULL, state TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0, payload TEXT NOT NULL DEFAULT '{}', error TEXT, created_by INTEGER, created_at TEXT NOT NULL, started_at TEXT, updated_at TEXT NOT NULL, finished_at TEXT);
CREATE TABLE IF NOT EXISTS job_nodes(job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, node TEXT NOT NULL, key TEXT, state TEXT NOT NULL, progress REAL NOT NULL DEFAULT 0, lane TEXT NOT NULL DEFAULT 'cpu', started_at TEXT, finished_at TEXT, log_tail TEXT, PRIMARY KEY(job_id,node));
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, type TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY, target_type TEXT NOT NULL, target_id TEXT NOT NULL, frame INTEGER, region TEXT, body TEXT NOT NULL, author_id INTEGER, parent_id INTEGER REFERENCES comments(id), resolved_at TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS takes(id INTEGER PRIMARY KEY, project_id TEXT NOT NULL, scene_id TEXT NOT NULL, segment_id TEXT NOT NULL, take_no INTEGER NOT NULL, provider TEXT NOT NULL, spoken_sha TEXT NOT NULL, path TEXT NOT NULL, accepted INTEGER NOT NULL DEFAULT 0, accepted_by INTEGER, accepted_at TEXT, UNIQUE(project_id,scene_id,segment_id,take_no));
CREATE TABLE IF NOT EXISTS bundles(id TEXT PRIMARY KEY, project_id TEXT NOT NULL, format TEXT NOT NULL, build_class TEXT NOT NULL, state TEXT NOT NULL, files TEXT NOT NULL, created_at TEXT NOT NULL, qc_report_sha256 TEXT);
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, target_hash TEXT NOT NULL, format TEXT NOT NULL, reviewer_id INTEGER NOT NULL, played_through REAL NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id INTEGER, verb TEXT NOT NULL, object TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gpu_status(card_uuid TEXT PRIMARY KEY, state TEXT NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_jobs_queue ON jobs(state,priority DESC,created_at);
CREATE INDEX IF NOT EXISTS ix_jobs_kind_project ON jobs(kind,project_id);
CREATE INDEX IF NOT EXISTS ix_events_resume ON events(id);
CREATE TABLE IF NOT EXISTS studio_profiles(kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL, document TEXT NOT NULL, author_id INTEGER NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(kind,id,version));
CREATE TABLE IF NOT EXISTS studio_episodes(id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), author_id INTEGER NOT NULL, request_key TEXT, request_hash TEXT NOT NULL, batch_position INTEGER NOT NULL, snapshot TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(author_id,request_key,batch_position));
CREATE TABLE IF NOT EXISTS studio_checkpoints(episode_id TEXT NOT NULL REFERENCES studio_episodes(id), stage TEXT NOT NULL, document TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(episode_id,stage));
CREATE TABLE IF NOT EXISTS studio_schedules(id TEXT PRIMARY KEY, author_id INTEGER NOT NULL, request TEXT NOT NULL, interval_minutes INTEGER NOT NULL, remaining INTEGER NOT NULL, next_at TEXT NOT NULL, last_episode TEXT REFERENCES studio_episodes(id), stopped INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS presenter_consents (
    profile_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    statement TEXT NOT NULL,
    recorded_by INTEGER NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (profile_id, version_id)
);
CREATE TABLE IF NOT EXISTS presenter_assets (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
    consent TEXT NOT NULL, owner_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS presenter_projects (
    id TEXT NOT NULL, revision INTEGER NOT NULL, document TEXT NOT NULL,
    owner_id INTEGER NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(id, revision)
);
CREATE TABLE IF NOT EXISTS presenter_profile_versions (
    id TEXT NOT NULL, version_id TEXT PRIMARY KEY, number INTEGER NOT NULL,
    name TEXT NOT NULL, kind TEXT NOT NULL, media TEXT NOT NULL, settings TEXT NOT NULL,
    created_at TEXT NOT NULL, UNIQUE(id, number)
);
CREATE TABLE IF NOT EXISTS presenter_consent_audio (
    profile_id TEXT NOT NULL, version_id TEXT NOT NULL, asset TEXT NOT NULL,
    PRIMARY KEY(profile_id,version_id)
);
CREATE TABLE IF NOT EXISTS motion_channels (
    id TEXT NOT NULL, version INTEGER NOT NULL, document TEXT NOT NULL, author_id INTEGER NOT NULL,
    PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS motion_schedules (
    id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, channel_version INTEGER NOT NULL,
    next_at TEXT NOT NULL, interval_minutes INTEGER NOT NULL, position INTEGER NOT NULL DEFAULT 0,
    last_job TEXT, stopped INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(channel_id,channel_version) REFERENCES motion_channels(id,version)
);

CREATE TABLE IF NOT EXISTS editor_projects (
    id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES users(id), title TEXT NOT NULL,
    revision INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS editor_revisions (
    project_id TEXT NOT NULL REFERENCES editor_projects(id), revision INTEGER NOT NULL,
    timeline TEXT NOT NULL, label TEXT NOT NULL, author_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL, restored_from INTEGER, PRIMARY KEY(project_id, revision)
);
CREATE TABLE IF NOT EXISTS editor_uploads (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES editor_projects(id),
    name TEXT NOT NULL, extension TEXT NOT NULL, bytes INTEGER NOT NULL, received INTEGER NOT NULL DEFAULT 0,
    license TEXT NOT NULL, created_at TEXT NOT NULL, job_id TEXT REFERENCES jobs(id)
);
CREATE TABLE IF NOT EXISTS editor_assets (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES editor_projects(id),
    name TEXT NOT NULL, extension TEXT NOT NULL, bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
    license TEXT NOT NULL, metadata TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id, sha256)
);
CREATE TABLE IF NOT EXISTS editor_job_results (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id), document TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS editor_review_notes (
    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, revision INTEGER NOT NULL, time_ms INTEGER NOT NULL,
    body TEXT NOT NULL, author_id INTEGER NOT NULL REFERENCES users(id), created_at TEXT NOT NULL, resolved_at TEXT,
    FOREIGN KEY(project_id, revision) REFERENCES editor_revisions(project_id, revision)
);
CREATE INDEX IF NOT EXISTS ix_editor_projects_owner ON editor_projects(owner_id, updated_at);
CREATE INDEX IF NOT EXISTS ix_editor_uploads_project ON editor_uploads(project_id);
CREATE INDEX IF NOT EXISTS ix_editor_review_revision ON editor_review_notes(project_id, revision, time_ms);

CREATE TABLE IF NOT EXISTS editor_skill_versions (
    owner_id INTEGER NOT NULL REFERENCES users(id), skill_id TEXT NOT NULL, version TEXT NOT NULL,
    manifest TEXT, digest TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('enabled','disabled','quarantined')),
    reason TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(owner_id, skill_id, version)
);
CREATE TABLE IF NOT EXISTS editor_skill_pins (
    project_id TEXT PRIMARY KEY REFERENCES editor_projects(id), owner_id INTEGER NOT NULL REFERENCES users(id),
    skill_id TEXT NOT NULL, version TEXT NOT NULL, digest TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS editor_skill_decisions (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id), project_id TEXT NOT NULL REFERENCES editor_projects(id),
    author_id INTEGER NOT NULL REFERENCES users(id), action TEXT NOT NULL CHECK(action IN ('accepted','rejected')),
    revision INTEGER NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL,
    FOREIGN KEY(project_id, revision) REFERENCES editor_revisions(project_id, revision)
);
CREATE TABLE IF NOT EXISTS editor_preferences (
    owner_id INTEGER NOT NULL REFERENCES users(id), id TEXT NOT NULL, version INTEGER NOT NULL,
    document TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','approved','disabled')),
    created_at TEXT NOT NULL, restored_from INTEGER, PRIMARY KEY(owner_id, id, version)
);
