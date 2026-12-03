CREATE TABLE art_galleries(code TEXT PRIMARY KEY, synthetic_label TEXT NOT NULL);
CREATE TABLE catalog_works(code TEXT PRIMARY KEY,gallery TEXT NOT NULL REFERENCES art_galleries(code),
    intake_ref TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL CHECK(revision>0));
CREATE TABLE work_editions(work TEXT NOT NULL REFERENCES catalog_works(code), revision INTEGER NOT NULL,
    invented_title TEXT NOT NULL, display_summary TEXT NOT NULL, technique TEXT NOT NULL, motif TEXT NOT NULL,
    source_ref TEXT NOT NULL UNIQUE, structure_labels TEXT NOT NULL, PRIMARY KEY(work,revision));
CREATE TABLE guardian_permissions(work TEXT NOT NULL, grant_rev INTEGER NOT NULL, work_rev INTEGER NOT NULL,
    authority_ref TEXT NOT NULL UNIQUE, level TEXT NOT NULL CHECK(level IN ('caption','citations','revoked')),
    opens_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, CHECK(expires_at>opens_at),
    PRIMARY KEY(work,grant_rev), FOREIGN KEY(work,work_rev) REFERENCES work_editions(work,revision));
CREATE TABLE visitor_passes(code TEXT PRIMARY KEY,gallery TEXT NOT NULL REFERENCES art_galleries(code),
    secret_hash TEXT NOT NULL UNIQUE, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
    disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1)));
CREATE TABLE pass_scopes(pass_code TEXT NOT NULL REFERENCES visitor_passes(code),work TEXT NOT NULL,
    grant_rev INTEGER NOT NULL, work_rev INTEGER NOT NULL,PRIMARY KEY(pass_code,work),
    FOREIGN KEY(work,grant_rev) REFERENCES guardian_permissions(work,grant_rev),
    FOREIGN KEY(work,work_rev) REFERENCES work_editions(work,revision));
CREATE TABLE gallery_dialogues(code TEXT PRIMARY KEY,pass_code TEXT NOT NULL REFERENCES visitor_passes(code),
    gallery TEXT NOT NULL REFERENCES art_galleries(code), created_at INTEGER NOT NULL, closed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE dialogue_turns(dialogue TEXT NOT NULL REFERENCES gallery_dialogues(code), turn_no INTEGER NOT NULL,
    request_ref TEXT NOT NULL UNIQUE, question TEXT NOT NULL, focus TEXT NOT NULL, selected TEXT NOT NULL,
    outcome TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(dialogue,turn_no));
CREATE TABLE evidence_packets(code TEXT PRIMARY KEY, dialogue TEXT NOT NULL, turn_no INTEGER NOT NULL,
    pass_code TEXT NOT NULL REFERENCES visitor_passes(code), bundle TEXT NOT NULL, digest TEXT NOT NULL,
    created_at INTEGER NOT NULL, UNIQUE(dialogue,turn_no),
    FOREIGN KEY(dialogue,turn_no) REFERENCES dialogue_turns(dialogue,turn_no));
