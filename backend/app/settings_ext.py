"""Settings kept out of `config.py` (it may only shrink): a base of `config.Settings`.

Clause review (#1477) and nothing-read (#1495) fields. They are read from the
environment exactly like every other setting (`Settings` inherits them).
"""

from pydantic import BaseModel, Field

#: Settings that change a review's answer only when moved off their default. They join
#: `config_version` only then, so adding one leaves every recorded hash and baseline as it was.
ANSWER_AFFECTING_WHEN_CHANGED = ("ai_division_scope_engine", "ocr_sheets_in_parts", "ocr_sheet_rec_model")


def answer_affecting_when_changed(settings) -> dict:
    """The settings above that are off their default, for `config_version`."""
    fields = type(settings).model_fields
    return {
        k: getattr(settings, k)
        for k in ANSWER_AFFECTING_WHEN_CHANGED
        if getattr(settings, k) != fields[k].default
    }


class SettingsExt(BaseModel):
    #: #1584 standards compiler (`standards_compiler.py`, `scripts/compile_standards.py`): Claude turns a held
    #: standard into version 2 rules on a database COPY; code verifies every quote; the rules are held until the
    #: owner approves them and change no verdict. OFF: nothing changes. Env: STANDARDS_COMPILER_ENABLED.
    standards_compiler_enabled: bool = False
    #: The model it asks. Env: STANDARDS_COMPILER_MODEL.
    standards_compiler_model: str = "claude-sonnet-5-5"
    #: Standard families it may send. API, ASME and NACE (cited as ISO 15156 / NACE MR0175) by the owner's decision on #1584 (2 Nov 2026), for this compiler
    #: only (the old converter keeps its own list). Setting it can narrow the list. Env: STANDARDS_COMPILER_FAMILIES.
    standards_compiler_families: str = "SAES,ISO,API,ASME,NACE"
    #: The default of `--max-usd`: the owner's USD 100 a day, across every standard, read from the spend ledger.
    #: Env: STANDARDS_COMPILER_MAX_USD_PER_DAY.
    standards_compiler_max_usd_per_day: float = Field(100.0, gt=0)
    #: Division scope's OWN engine (owner decision, 2 Nov 2026): `claude` reads a standard's
    #: part scopes on the Claude API (`division_text.claude_reader`), under the provider
    #: switch, both egress flags, the approved and block lists, the answer cache and the USD
    #: caps. Anything else stays on the local model; in a Claude-lane run that is skipped and
    #: listed as not checked. Env: AI_DIVISION_SCOPE_ENGINE.
    ai_division_scope_engine: str = "ollama"
    #: #805 plan change 6, part A: the rulebook's version 2 tables (`rulebook_v2.py`, `scripts/rulebook_v2.py`), on a
    #: database COPY. No verdict reads them; no rule is in force until a person approves it. OFF: nothing is read,
    #: created or written. Env: RULEBOOK_V2_ENABLED.
    rulebook_v2_enabled: bool = False
    #: #805 plan change 6: a review reads the approved version 2 rules for the document's equipment type beside version
    #: 1 (`rulebook_v2_review.py`). Needs RULEBOOK_V2_ENABLED and the tables, so a database copy today. OFF: a review
    #: reads none of it and is byte-identical. Env: RULEBOOK_V2_REVIEW_ENABLED.
    rulebook_v2_review_enabled: bool = False
    #: #805 order 3 Nov STEP 5: the register of every edition of a standard with its issue date
    #: (`standard_editions.py`), on a database COPY. The pure choice of edition needs no switch. OFF: nothing is read,
    #: created or written. Env: STANDARD_EDITIONS_ENABLED.
    standard_editions_enabled: bool = False
    #: L3 (planner 26 Nov 2026 14:45): the switch of the routing by document family (`document_groups`). OFF (default; update 12
    #: review B1, the owner's baseline: nothing may change what a Claude review produces until a scored read says better): a paper
    #: the method calls `other` is reviewed as `other`, as before. On: with its family's rule labels, method books and checklist
    #: floor. Either way the paper is placed, logged "new kind seen" when no list holds it, and labelled "not yet scored for this kind".
    kind_family_route_enabled: bool = False
    #: Order 14 builder H, the cross-document check, lane 1 (`cross_doc.py`): exact facts by code across the papers of one
    #: package (tag, number plus unit after conversion, standard plus edition), each a Question with both quotes found on their
    #: pages. OFF: a review keeps builder C's check by tag (`tag_cross`) exactly. Env: CROSS_DOC_FACTS_ENABLED.
    cross_doc_facts_enabled: bool = False
    #: Lane 2 (`cross_doc_meaning.py`): meaning mismatches the LOCAL model finds, shown only as a Question to the engineer on
    #: "All points" (never sent, never Pass or Fail). OFF: nothing is asked. Env: CROSS_DOC_MEANING_ENABLED.
    cross_doc_meaning_enabled: bool = False
    #: Lane 2's local model (never the 35B, owner 25 Nov 2026). Env: CROSS_DOC_MEANING_MODEL.
    cross_doc_meaning_model: str = "ministral-3:14b"
    #: #805 plan change 6: a second call per compiled rule names its field from the equipment type's fixed list
    #: (`rule_field_naming.py`, `scripts/name_rule_fields.py`). "off" sends nothing; "claude" goes through
    #: `reader_transport`, under the compiler's gates and caps. Env: RULE_FIELD_NAMING_ENGINE.
    rule_field_naming_engine: str = "off"
    #: #1584, the proof run only: a rule forbidding a material decides through the owner-signed grade table
    #: (`material_reference.py`), and each finding says it is not engineer-confirmed. Env: MATERIAL_REFERENCE_ENABLED.
    material_reference_enabled: bool = False
    #: Who proposes that table: "off" sends nothing. One call, no document text. Env: MATERIAL_REFERENCE_ENGINE.
    material_reference_engine: str = "off"
    #: Sonnet, not Haiku: one short call, and a wrong family is what a verdict would rest on. Env: MATERIAL_REFERENCE_MODEL.
    material_reference_model: str = "claude-sonnet-5-5"
    #: #805 plan change 6, the owner's to turn on: an owner's written note on a context-dependent rule lets that rule
    #: decide, and the finding says so. It lifts the context flag only, never an unverifiable condition or a low reading
    #: confidence. OFF: such a rule is a Query. Env: OWNER_NOTE_LIFTS_CONTEXT_FLAG_ENABLED.
    owner_note_lifts_context_flag_enabled: bool = False
    #: The model of that step. Env: RULE_FIELD_NAMING_MODEL.
    rule_field_naming_model: str = "claude-haiku-5-5"
    #: AI clause review of a PROCEDURE or SPECIFICATION submittal (`clause_review.py`):
    #: one requirement at a time against the 4 most relevant small passages of the
    #: submittal, on the local model unless its engine says otherwise, every
    #: quote verified by code on the stored page text, never a verdict. OFF: nothing
    #: changes. Env: CLAUSE_REVIEW_ENABLED.
    clause_review_enabled: bool = True
    #: The clause review's OWN engine (owner order, 2 Nov 2026). `claude`: every applicable requirement by
    #: Message Batch (`clause_review_claude.py`), under the provider switch, both egress flags, the approved
    #: and block lists, the answer cache and the USD caps. Anything else: the local model, with its limit.
    #: LP3 (17 Nov 2026): in a Claude-lane review run it also governs the clause-check proposal (`ai_requirements.CLAUSE_TASK`,
    #: one rule-book sentence per call, step `ai_task:clause_check_proposal`). Env: AI_CLAUSE_REVIEW_ENGINE.
    ai_clause_review_engine: str = "ollama"
    #: How often the idle worker asks the API about a batch. Env: CLAUSE_REVIEW_BATCH_POLL_SECONDS.
    clause_review_batch_poll_seconds: float = Field(300.0, gt=0)
    #: Hours after which nothing new is sent and an ask never sent is counted so. The API ends a batch by 24 h.
    #: Env: CLAUSE_REVIEW_BATCH_WAIT_HOURS.
    clause_review_batch_wait_hours: float = Field(26.0, gt=0)
    #: Days a sent ask's result is still read, because it may be paid for (the API keeps results about 29 days). After
    #: that it is charged at its worst case, marked estimated. Env: CLAUSE_REVIEW_BATCH_READ_DAYS.
    clause_review_batch_read_days: float = Field(29.0, gt=0)
    #: The time allowed per page of the document; the run stops cleanly when
    #: pages x this is spent and names the requirements not reviewed. Measured
    #: minutes per page is recorded on the run. Env: CLAUSE_REVIEW_SECONDS_PER_PAGE.
    clause_review_seconds_per_page: float = Field(90.0, gt=0)
    #: At most this many requirements per run (the rest are named as not reviewed);
    #: 0 = no count cap. Env: CLAUSE_REVIEW_MAX_REQUIREMENTS.
    clause_review_max_requirements: int = Field(60, ge=0)
    #: Whole-document clause review: the 60-requirement count cap is lifted and the run
    #: is bounded by ONE time budget instead; what the budget leaves unread is named
    #: ("N of M reviewed; K not reviewed (time budget of T s reached); first not
    #: reviewed: ..."), never a pass. This mode is the LOCAL model; stored answers are
    #: reused. OFF: the count cap and the per-page budget behave as before.
    #: Env: CLAUSE_REVIEW_WHOLE_DOCUMENT_ENABLED.
    clause_review_whole_document_enabled: bool = False
    #: Seconds for the whole clause review of one run in whole-document mode. Default 7200
    #: (2 h): a local call with thinking is about 20 to 60 s (timeout 600 s), so this reads
    #: roughly 120 to 360 requirements, and it stays under the 3 h stale limit of the heavy
    #: lock. Checked between calls, so one call started near the end can overrun it by up to
    #: clause_review_call_timeout_s (600 s): worst case about 7800 s. Env: CLAUSE_REVIEW_TIME_BUDGET_S.
    clause_review_time_budget_s: float = Field(7200.0, gt=0)
    #: Seconds one local call may take, and its output cap (thinking is on, and
    #: its tokens count). Env: CLAUSE_REVIEW_CALL_TIMEOUT_S, CLAUSE_REVIEW_NUM_PREDICT.
    clause_review_call_timeout_s: float = Field(600.0, gt=0)
    clause_review_num_predict: int = Field(6000, ge=512)
    #: #1495 (kept here so `config.py` does not grow): a review whose submittal has
    #: no current fact AND no page text or reading ends failed "nothing read", never
    #: completed. Pages read with no datasheet field are NOT failed. OFF: nothing
    #: changes. Env: NOTHING_READ_FAILS_ENABLED.
    nothing_read_fails_enabled: bool = True
    #: #1479 specification kit (preparation, `spec_kit.py`): a DRAFT must-contain list per
    #: discipline looked up in a specification's own pages, no model; numeric limits
    #: cross-checked with a datasheet of the same number or tag. Engineer rows only.
    #: OFF: nothing changes. Env: SPEC_KIT_ENABLED.
    spec_kit_enabled: bool = False
    #: #1472 (kept here so `config.py` does not grow): the datasheet checks read ONE value where
    #: a sheet prints a range twice (a plain note on one reading), and a combined "a / b / c"
    #: label answers each text attribute it names. OFF: nothing changes.
    #: Env: DATASHEET_ONE_VALUE_ENABLED.
    datasheet_one_value_enabled: bool = True
    #: #1607: `scripts/crs_bench.py` also runs the planted-defect sheets on its own copy and
    #: prints the table. Printed only: the gate does not read it until the baseline is
    #: stable. OFF: the bench runs no scorer. Env: PLANTED_DEFECTS_BENCH_ENABLED.
    planted_defects_bench_enabled: bool = False
    #: A datasheet field the sheet gives is not reported missing or conflicting for two general reasons: a split
    #: abbreviation ("tube o d" for O.D.) is joined before the role table is read, and a reading with no unit
    #: beside a reading of the same number with one is one value. Never decides (see `label_match`). OFF: nothing
    #: changes. Env: DATASHEET_LABEL_JOIN_ENABLED.
    datasheet_label_join_enabled: bool = True
    #: #1484 (parked kits, preparation): the same look-up routed by document KIND for a kind a held
    #: standard covers (drawing, from SAES-A-202): a DRAFT must-contain list, no model, engineer
    #: rows only. Transmittal (#1482) and contract (#1483) have no held standard and no kit.
    #: OFF: nothing changes. Env: PARKED_KITS_DRAFT_ENABLED.
    parked_kits_draft_enabled: bool = False
    #: #1482 transmittal kit (`transmittal_kit.py`): for a transmittal, header fields not stated, its
    #: table of listed documents read by code, the listed revision and sheet count compared with the
    #: held document, and a required-submissions list named at run time (CLIENT DATA, read from the
    #: local DB only). No model; engineer rows only, never a verdict. OFF: nothing changes.
    #: Env: TRANSMITTAL_KIT_ENABLED.
    transmittal_kit_enabled: bool = True
    #: #1482: comma-separated ids of the held documents that are the required-submissions list;
    #: empty skips that step with one note. Env: TRANSMITTAL_REQUIRED_LIST_DOCUMENT_IDS.
    transmittal_required_list_document_ids: str = ""

    #: #1474: the document KIND (router table `document_kinds`) chooses the rule set: a
    #: document whose kind is anything but datasheet gets no equipment datasheet checklist and
    #: no equipment-type standards, and its equipment type drives no review step (`kind_rules.py`).
    #: unknown / undecided keeps today's behaviour, marked. OFF: nothing changes.
    #: Env: KIND_CHOOSES_RULES_ENABLED.
    kind_chooses_rules_enabled: bool = True
    #: Standards by ROLE and document KIND (`kind_standards.py`, `reference/standard_roles.json`, owner order 3 Nov): a
    #: procedure or study leaves out equipment design standards and says so in the run note; the method standards it
    #: needs, when not held, are named once. OFF: nothing changes. Env: STANDARD_ROLES_BY_KIND_ENABLED.
    standard_roles_by_kind_enabled: bool = False
    #: Rules by equipment scope (`equipment_scope.py`): a rule whose own scope (its single-equipment
    #: standard, or its document kind) names a DIFFERENT equipment type or
    #: kind than the submittal's is left out and counted in a note; unknown scope stays in. Narrowing
    #: only. OFF: nothing changes. Env: RULES_BY_EQUIPMENT_SCOPE_ENABLED.
    rules_by_equipment_scope_enabled: bool = False
    #: Rule equipment scope on extraction (`rule_equipment_scope.py`): each extracted rule's
    #: equipment type is read from its own clause wording or heading chain and stored in
    #: `standard_requirements.equipment_type` with a quote, page and method; unknown stays empty.
    #: Local only, no model, no socket. OFF: nothing changes. Env: RULE_EQUIPMENT_SCOPE_EXTRACT_ENABLED.
    rule_equipment_scope_extract_enabled: bool = False
    #: Optional local-model pass of `scripts/reextract_rule_equipment_scope.py` for clauses the code
    #: left unknown (local Ollama via `model_transport` only, code verifies the quote). OFF.
    #: Env: RULE_EQUIPMENT_SCOPE_MODEL_ENABLED.
    rule_equipment_scope_model_enabled: bool = False
    #: #1478 pump kit PREPARATION: append the DRAFT pump cards of `reference/pump_kit_draft.json`
    #: (a held standard requires the value, not already in the checklist) to the Centrifugal Pump
    #: checklist. Draft only, never decides, local only. OFF: nothing changes. Env: PUMP_KIT_DRAFT_ENABLED.
    pump_kit_draft_enabled: bool = False
    #: #1475 finding: a value exactly AT a percent / factor limit ("1.05 x operating pressure",
    #: "10 % above", "110 % of the MAWP") can read just under it in some units by float rounding and
    #: fail wrongly. ON: the limit comparison ignores float noise (1e-9 relative), never wider.
    #: The owner should switch this on promptly: it removes a possible wrong Fail. OFF: nothing
    #: changes. Env: AT_LIMIT_PRECISION_ENABLED.
    at_limit_precision_enabled: bool = False
    #: #1512: a value printed under a % label with a fraction-sized number ("0.30 %": 0.30 % or the
    #: fraction 0.30 = 30 %?) is never decided on the percent cards (PSV-27, PSV-28, PSV-29); it goes
    #: to the engineer with the reason. The owner should switch this on promptly: it removes a possible
    #: wrong approval. OFF: nothing changes. Env: PERCENT_KIND_CHECK_ENABLED.
    percent_kind_check_enabled: bool = False
    #: #1503 CRS EXPORT QUALITY (`crs_export_quality.py`): one row per section + clause, no
    #: empty rows, a page or "page not found (reason)" on every row, comments at most 350
    #: characters, Reasoning and Rule trust on an Internal sheet the contractor copy lacks,
    #: the standards sheet without "Considered, not applied", "not in your library" by kind,
    #: Priority from the fixed list. EXPORT ONLY: no verdict, status or finding changes.
    #: OFF: nothing changes. Env: CRS_EXPORT_QUALITY_ENABLED.
    crs_export_quality_enabled: bool = False
    #: #1503 remainder, needs the switch above: rows with no page merge on one clause when
    #: they print the same reason (a safety tick stays its own row), a comment that was only the
    #: "not yet proven" flag counts as no comment, more spellings of a material standard, and
    #: the screen shows the Internal sheet. EXPORT ONLY. OFF: as #1509 left it.
    #: Env: CRS_EXPORT_QUALITY_STRICT_ENABLED.
    crs_export_quality_strict_enabled: bool = False
    #: #1503 owner decision (`crs_one_row.py`): rows with the same clause, problem, value and
    #: verdict are one row listing every tag, page and sentence; a "did not reference X" row goes when
    #: nothing in scope requires X, counted and named in Review notes. On, the export views of
    #: the two switches above merge nothing more. Findings are never touched. OFF: as it was.
    #: Env: CRS_ONE_ROW_PER_PROBLEM_ENABLED.
    crs_one_row_per_problem_enabled: bool = False
    #: Owner order 3 Nov (item 14): ONE note at the top of the INTERNAL CRS copy, saying the rules used are
    #: drafts checked by code unless the row's Rule trust text says a person approved it, and that an engineer must confirm. Export text
    #: only; no row, verdict or number changes. OFF: the sheet is as it was. Env: CRS_RULES_NOTE_ENABLED.
    crs_rules_note_enabled: bool = False
    #: Owner 3 Nov 11:40 (a): with the switch above, rows with the same problem, field, value, verdict and page are
    #: one row whatever the clause or standard; the merged row lists every reference, tag and page. OFF: the
    #: clause is part of the key, as merged in #1648. Env: CRS_ONE_ROW_IGNORE_CLAUSE_ENABLED.
    crs_one_row_ignore_clause_enabled: bool = False
    #: #1591: on that export, a row with no page says the section or field it is about and why it
    #: has no page, never "page not found". A page still comes only from a verified quote. Needs
    #: CRS_EXPORT_QUALITY_ENABLED. OFF: nothing changes. Env: CRS_PAGE_CELL_FIELD_ENABLED.
    crs_page_cell_field_enabled: bool = False
    #: #1480 vessel kit PREPARATION (parked, milestone 58): append the DRAFT vessel cards of
    #: `reference/vessel_kit_draft.json` (a held standard requires the value, not already in the
    #: checklist) to the Pressure Vessel checklist. Draft only, never decides, local only, every
    #: row held for the engineer. OFF: nothing changes. Env: VESSEL_KIT_DRAFT_ENABLED.
    vessel_kit_draft_enabled: bool = False
    #: #1515 a number written without its leading zero (".30", "-.5") is the decimal it is, in
    #: `numparse.parse_value` and in `claims.extract_measurements` (".5 mm" was dropped); a stranded
    #: or glued dot (".5.3", "x.5") is no value. OFF: ".30" reads as 30 and ".5 mm" is dropped,
    #: as before. Env: LEADING_DOT_DECIMAL_ENABLED.
    leading_dot_decimal_enabled: bool = False
    #: Kit proof 1 Nov: a page whose lines are mostly measured values (a datasheet page) is never set
    #: aside as book front matter because of a copyright footer, so the fact reader sees it. OFF: the
    #: footer decides as before. Takes effect when a document is (re)chunked.
    #: Env: DATA_PAGE_NOT_FRONTMATTER_ENABLED.
    data_page_not_frontmatter_enabled: bool = True
    #: #1478 kit proof 1 Nov: a line carrying a front-matter marker ("Copyright ... All rights
    #: reserved.") that repeats on three or more pages is the document's running footer, so it is
    #: not counted as front-matter evidence on any page; a vendor sheet's drawing pages under it were
    #: set aside and never read. OFF: the footer counts as before. Takes effect when a document is
    #: (re)chunked. Env: RUNNING_FOOTER_NOT_FRONTMATTER_ENABLED.
    running_footer_not_frontmatter_enabled: bool = False
    #: 1 Nov proof of IOGP S-619 (public vessel spec): 25 of 85 pages are a drawing (one picture over
    #: 47 % of the page) under a 100-150 character running header; the router needs 50 % coverage, so
    #: they were never recognised and the chunker dropped them. ON: a page where one picture covers a
    #: quarter and the text layer is furniture only (300 characters or less) goes to recognition.
    #: OFF: unchanged. Takes effect on a new upload or `scripts/reroute_ocr.py`.
    #: Env: FIGURE_PAGE_OCR_ENABLED.
    figure_page_ocr_enabled: bool = False
    #: 1 Nov proof of a public filled pump sheet (#1478): the duty-point table (a header line of names with
    #: bracketed units, lines of numbers under it) gave no fact, and three stacked label lines in one table cell
    #: were joined into one jumbled label. ON: a header line of unit-bearing names with numbers under it gives one
    #: label/value per number (row number kept when several rows); a cell of three or more short capitals-only
    #: label lines is unreadable (no row keyed from it). OFF: unchanged. Plain code, no model.
    #: Takes effect on the next extraction. Env: PAGE_COLUMN_ROWS_ENABLED.
    page_column_rows_enabled: bool = False
    #: #1522 a playbook element (`playbooks._match`) is "present" only when the matching passage is
    #: the element's OWN section (a cue in its heading or section title); a passing mention in the
    #: body of another section becomes "unclear" (an engineer row), never "present". OFF: a passage
    #: holding a cue of every group is present wherever it sits, as before.
    #: LIMITS: a heading counts only if it holds one of the element's cues; e.g. 'Study Team' alone is
    #: unclear (recall lost on purpose). A loose heading holding a generic cue ('Participants',
    #: 'Safety report summary') still counts as present; not fixed here.
    #: Env: PLAYBOOK_SECTION_PRESENCE_ENABLED.
    playbook_section_presence_enabled: bool = True
    #: Owner decision 1 Nov (#1522): with PLAYBOOK_SECTION_PRESENCE also on, a playbook element whose
    #: standard is NOT held still gets the section-presence check. Missing: "Section not found: <element>.
    #: Required by <standard clause> per the draft HAZOP checklist (not yet engineer-approved); standard not
    #: held, its text is not quoted; engineer to confirm." (SIL: "draft SIL checklist"; "approved" only once
    #: an engineer signs the playbook off.) Found: the page and the section heading, content not checked,
    #: engineer to confirm. Unclear stays unclear, and so does an element with no section of its own that one
    #: passage elsewhere states in full (never "Section not found"); an unclear row quotes that passage (at
    #: most 15 words, verified on the cited page's text, else says no quote was verified). A document with no section
    #: heading read (e.g. a PDF chunked without headings): could not be checked. The state stays
    #: standard_not_held: never met, never compliant. LIMIT: a removed section whose content is still
    #: stated in full elsewhere is "unclear", not "not found".
    #: OFF (or presence off): "<standard> is not in the library" as before.
    #: Env: PLAYBOOK_PRESENCE_WITHOUT_STANDARD_ENABLED.
    playbook_presence_without_standard_enabled: bool = True
    #: #1522 (b) a review run of a document whose stored kind is `procedure` looks up the playbooks of
    #: that kind whose title phrase is in the procedure's cover lines (and no excluded phrase) and adds one CRS row per element as an
    #: ENGINEER row (`procedure_playbook_rows`): never compliant, "found, engineer to confirm" with the page
    #: quote, 'unclear'/'missing' say so, a standard not held is never met. None matched: no rows and one
    #: review note. No model. OFF: the CRS is byte-identical. Env: PROCEDURE_PLAYBOOK_ROWS_ENABLED.
    procedure_playbook_rows_enabled: bool = True
    #: #1481 heat exchanger kit PREPARATION (parked, milestone 58): append the DRAFT exchanger cards of
    #: `reference/exchanger_kit_draft.json` (the held standard SAES-E-004 requires the value, not already in the
    #: checklist) to the Heat Exchanger checklist. Draft only, never decides, local only, every row held for the
    #: engineer. OFF: nothing changes. Env: EXCHANGER_KIT_DRAFT_ENABLED.
    exchanger_kit_draft_enabled: bool = False
    #: #1525 per-review audit report: `review_audit.py` writes AUDIT.md + AUDIT.json (pages read, standards,
    #: rules compared, AI use, gates, CRS) for each finished review, from what the run stored. Local files only,
    #: export only, no verdict changes, no model, no socket, no document text beyond page and clause numbers
    #: and stored quote snippets. OFF: nothing is written. Env: REVIEW_AUDIT_REPORT_ENABLED.
    review_audit_report_enabled: bool = True
    #: Folder the audit files go under (`<date>-<run id>/`). Empty = `~/project/mirror/proof`.
    #: Env: REVIEW_AUDIT_DIR.
    review_audit_dir: str = ""
    #: One intake layer (W5b-01, #525, part 1): extraction reads every file through `intake.read` (PDF and
    #: Word as today; Excel one page per visible sheet; an image one page waiting for OCR) and a file it
    #: cannot read is refused with a reason. Local only, no model, no socket. OFF: nothing changes.
    #: Env: ONE_INTAKE_ENABLED.
    one_intake_enabled: bool = False
    #: A Word file's real pages (`docx_reader`): its saved page markers number its blocks, its tables
    #: and pictures are counted against what reached the reader, and an embedded picture goes to the
    #: local OCR engine (`word_pictures`; no Claude lane, no reader model). No markers: the section
    #: heading is shown in the page cells, but comment text can still say a part number is a page, so
    #: this must not go on for Word files with no markers. OFF: reading parts as before, nothing recognised,
    #: nothing stored. Env: WORD_PAGE_MARKERS_ENABLED.
    word_page_markers_enabled: bool = False
    #: The LibreOffice program that turns an EMF/WMF picture of a Word file into a PNG (`vector_convert`). Empty: `soffice` on the PATH,
    #: else the macOS app path; none found: the picture says "picture not readable: EMF/WMF". Local only. Env: SOFFICE_PATH.
    soffice_path: str = ""
    #: #525 slice 2 (with ONE_INTAKE_ENABLED on as well): the upload accepts PNG, JPEG and TIFF images
    #: (stored as picture-only PDF pages beside the original, so OCR reads them like a scanned page) and
    #: indexes .xlsx workbooks, each sheet chunked with a sheet + cell-range citation. Local only, no
    #: model, no socket. OFF: images refused and workbooks stored-not-indexed, as today.
    #: Env: INTAKE_IMAGES_XLSX_ENABLED.
    intake_images_xlsx_enabled: bool = False
    #: #525 slice 3 (with ONE_INTAKE_ENABLED on as well): every page of every file is stored as numbered
    #: text and table blocks with a hash and one citation form (`intake_blocks`), and recognition keeps a
    #: scanned page's table grid from where its lines sit. Additive: nothing reads the blocks yet. Local
    #: only, no model, no socket. OFF: nothing is stored. Env: INTAKE_BLOCKS_ENABLED.
    intake_blocks_enabled: bool = False
    #: #645 slice 3 (`ai_requirement_chunks.py`): the LOCAL model reads a held standard chunks
    #: and proposes single limits; code verifies every field; drafts only.
    #: OFF: nothing is read or stored. Env: AI_REQUIREMENT_EXTRACTION_ENABLED.
    ai_requirement_extraction_enabled: bool = False
    #: #645 slice 3: a quote from a chunk ACROSS pages is cited to the one page whose own text holds
    #: it whole (none or several: refused, as before); accept checks it there again. No new model call.
    #: OFF: such a quote is refused (page uncertain). Env: AI_REQUIREMENT_QUOTE_PAGE_ENABLED.
    ai_requirement_quote_page_enabled: bool = False
    #: #645 slice 4: a run of the extraction above reads only chunks this model has not read yet
    #: (a chunk with an unread passage is read again), so runs walk the whole standard; the answer
    #: says how many chunks are left. No new model call. OFF: the first chunks every run, as before.
    #: Env: AI_REQUIREMENT_EXTRACTION_RESUME_ENABLED.
    ai_requirement_extraction_resume_enabled: bool = False
    #: Owner decision 1 Nov (part of #1478): ONLY the title block (`classification.title_block_lines`) sets
    #: the equipment type; a section or panel heading in the page body never does (a pump sheet's 'MOTOR
    #: DATA' panel made it a Motor). None or two different types in the title block: the type is NULL,
    #: marked 'engineer to confirm', with a Review note; no checklist is chosen. The standards step still runs with no equipment term: the
    #: first 5 standards the sheet's own words match are kept and say so, the rest are named as not checked. No
    #: type is taken from the body: no heading, title or field reads as the equipment. OFF: unchanged.
    #: Env: EQUIPMENT_FROM_TITLE_BLOCK_ENABLED.
    equipment_from_title_block_enabled: bool = False
    #: #1476/#1522 (owner, 1 Nov): a PDF's section headings are also read from how a line is set
    #: (`pdf_headings`): a font larger than the body, or bold where the body is not, on a short title-like
    #: line standing alone with body text after it; or, in body type, a short line opening with a dotted
    #: section number (1.2, A.1). A lone '1.' never. Part of the chunk signature: ON marks every stored PDF stale until re-chunked.
    #: OFF: nothing is read, chunks and signature byte-identical. Env: PDF_HEADING_DETECTION_ENABLED.
    pdf_heading_detection_enabled: bool = False
    #: Order 4b: an expired sign-in (a 401) tells the reader so, once, on the sign-in form, and says
    #: unsaved decisions are kept; while signed in the page also asks `/api/auth/me` once a minute,
    #: because reads outside the gated routes answer an empty 200 instead of a 401. Sent to the page on
    #: the signed-in user (`Me.session_expired_notice`). OFF: the form with no reason and no extra
    #: request, as before. Env: SESSION_EXPIRED_NOTICE_ENABLED.
    session_expired_notice_enabled: bool = False
    #: #1592 items d and e: the CRS notice names each part that could not be checked by what it is,
    #: and the internal copy says in plain words why rows say ENGINEER TO TICK. Words only: no row,
    #: verdict or count changes. OFF: nothing changes. Env: CRS_PLAIN_NOTES_ENABLED.
    crs_plain_notes_enabled: bool = False
    #: Test B / HAZOP (part of #805): the playbook review indexes attachment, appendix, annex, table and item titles
    #: at review time (in memory, nothing stored), so an element whose section is an attachment is found; a title
    #: is about an element only through a cue that is not a generic title word; a partial own-section hit says
    #: "the closest section", never "a section of its own was found". OFF: as it was. Env: SECTION_INDEX_ENABLED.
    section_index_enabled: bool = False
    #: Owner 3 Nov (test B): a part printed alone in a materials list ("IMPELLER: <material>") or a seal stated in a
    #: sentence fills its field (impeller / shaft / casing material, seal type) when ALL of `part_name_roles`'s
    #: strict rules hold, in the form reader's label gate and in the stored-facts check. OFF: as it was.
    #: Env: FORM_PART_NAME_ROLES_ENABLED.
    form_part_name_roles_enabled: bool = False
    #: Owner order 3 Nov 11:40 (item 14c): the contractor copy never tells the contractor that an engineer
    #: must confirm or check anything: wording about the engineer is cut from its comments, and a code check
    #: (`crs_export_quality.engineer_words_in`) names any left. Internal copy unchanged.
    #: OFF: as it was. Env: CRS_CONTRACTOR_NO_ENGINEER_WORDS_ENABLED.
    crs_contractor_no_engineer_words_enabled: bool = False
    #: Owner 3 Nov 12:20: a cited standard is never called "does not appear to apply" on the table's word
    #: alone (the table lists what a standard governs, not what its scope clause excludes: a pressure-vessel
    #: standard can apply to a pump's package). With no scope shown to exclude the equipment, it is a Query for
    #: the engineer (`declared_check`). OFF: as it was. Env: STANDARD_SCOPE_NOT_NO_ENABLED.
    standard_scope_not_no_enabled: bool = False
    #: Owner 3 Nov 11:40 (b): a value the sheet gives that only a DRAFT rule checks, with nothing found, writes no
    #: CRS row; it is listed on the internal-only sheet "Compliance list" as "No issue found (draft rule)".
    #: Findings are untouched. OFF: as it was. Env: CRS_COMPLIANCE_LIST_ENABLED.
    crs_compliance_list_enabled: bool = False
    #: Owner order 10 Nov, step 4 (#805 Cycle 2): which sheet shows a row, by the stored hold reason (`crs_routing`).
    #: R1 a "did not reference X" row stays only when the held project specification requires X with a verified quote;
    #: R2 a check held because its applicability condition is not stated and R3 a check held for two values under a
    #: draft rule, with a stated value, go to the internal "Compliance list" with the reason; R4 a cited standard that
    #: does not appear to apply is named in the Review notes, not a comment; a draft-rule Pass held as `rule_not_proven`
    #: is listed as "No issue found (draft rule)" (`compliance_list._draft_pass`). No verdict changes. OFF: as it was.
    #: Env: CRS_ROUTING_BY_HOLD_REASON_ENABLED.
    crs_routing_by_hold_reason_enabled: bool = False
    #: Owner order 11 Nov (#805), owner answer: on the CONTRACTOR copy only, the rows held because the sheet marks
    #: a value as deferred ("By Contractor", "TBA"; hold reason `deferred_marker`) are ONE query row asking for the
    #: confirmed figures, each field still named with its tag and page (`crs_by_contractor`). The internal copy keeps
    #: one row per field; a row with the engineer's own words, a contractor reply or a closed number keeps its own
    #: row. Export only, no verdict changes. OFF: as it was. Env: CRS_BY_CONTRACTOR_ONE_ROW_ENABLED.
    crs_by_contractor_one_row_enabled: bool = False
    #: Owner order 11 Nov, step 2 (#805): paper kind first. Every paper gets one kind of a closed list (datasheet,
    #: procedure, contract, drawing, test record, other) from its own cover and title words (`paper_kind`), before
    #: the equipment type; a procedure or a contract keeps an equipment type only as a SECONDARY label, never the
    #: main one. Classification only, never access control (rule 5). No model. OFF: as it was.
    #: Env: PAPER_KIND_FIRST_ENABLED.
    paper_kind_first_enabled: bool = False
    #: Owner 3 Nov: on the export-quality path, an internal-copy row whose comment is only the "AI suggestion
    #: awaiting an engineer's decision" sentence leaves the CRS sheet; its AI words go to the Review notes.
    #: Needs CRS_EXPORT_QUALITY_ENABLED. OFF: as it was. Env: CRS_DROP_PLACEHOLDER_ROWS_ENABLED.
    crs_drop_placeholder_rows_enabled: bool = False
    #: #1608 (plan change 6 G): at the end of each comparison the run stores its rulebook (version used, rules applied,
    #: fingerprint) and the ticks imported; the internal CRS gets a "Run record" sheet with those, the run's models and
    #: the could-not-check list, which says so when empty (`run_record`). OFF: nothing stored, no sheet.
    #: Env: RUN_RECORD_ENABLED.
    run_record_enabled: bool = False
    #: Plan change 6 part B: one meaning of "checked" (`coverage_pair`). The CRS review notes and the
    #: screen's coverage lines print risk and coverage from the one function, in place of the clause
    #: coverage line (stored rows, checklist-covered rules added). The bench and the board call print
    #: the pair always. Also what "ready" means (`reading_state`): vectors complete and every page and
    #: picture read or listed as not read. OFF: every screen and CRS word as before. Env: ONE_CHECKED_DEFINITION_ENABLED.
    one_checked_definition_enabled: bool = False
    #: #1568: a page recognition failed on because the stored file could not be opened holds the document
    #: at partially_searchable with the reason (`reading_state`, `page_not_read.is_file_error`), and the OCR
    #: pools carry the parent's data directory to their workers (`stored_paths.pool_options`). Any other recognition
    #: failure stays as it was. Works with ONE_CHECKED_DEFINITION_ENABLED on or off. OFF: byte-identical,
    #: and at the next start a document it held goes back. Env: OCR_FILE_ERROR_HOLD_ENABLED.
    ocr_file_error_hold_enabled: bool = False
    #: Owner's text on #1584: a rule the owner approved (`approval.tier == "owner"`) may decide a verdict, labelled
    #: "AI-built, quote-verified, owner-approved" (`rule_trust.tier_for_approved`), never "engineer-approved". Code
    #: still compares a read value; a safety-tier COMPLIANT keeps the engineer's tick and, until ticked, no Approved
    #: code. On with no such rule in a run, and OFF, the run's output is byte-identical.
    #: Env: OWNER_APPROVED_RULES_DECIDE_ENABLED.
    owner_approved_rules_decide_enabled: bool = False
    #: Owner order 3 Nov (item 14): a rule an ENGINEER approved may decide Pass, Fail or Query like an
    #: owner-approved one, labelled engineer-approved. Needs the switch above. A draft, a rejected or an
    #: unsigned rule never decides. OFF: only the owner's approval decides. Env: ENGINEER_APPROVED_RULES_DECIDE_ENABLED.
    engineer_approved_rules_decide_enabled: bool = False
    #: #1638: a checklist `required` row only asks that a field is stated. ON: it counts for
    #: no approval and is not a decided rule, and is named "stated, not checked". OFF: a
    #: Pass like any other. Env: PRESENCE_NOT_PASS_ENABLED.
    presence_not_pass_enabled: bool = False
    #: Part of #805, 3 Nov: two DRAFT relief-valve process items (fluid phase, sour service; the
    #: governing relief case is already PSV-S05) are added to the checklist. They carry status "draft
    #: (engineer to approve)": a missing value is "Not stated ... Contractor to provide", a stated value
    #: gives no verdict, sour service stated "yes" is a Query for materials. OFF: the checklist is
    #: byte-identical. Env: DRAFT_PROCESS_ITEMS_ENABLED.
    draft_process_items_enabled: bool = False
    #: Order 4c, 2 Nov: the CRS of a procedure or other non-datasheet kind. It never shows or stores an
    #: equipment type (`document_classification` keeps its value: subject gates still read it); a row's page
    #: cell comes from its verified quote; no document id in Item No: the document number or a suggestion
    #: marked as a guess, else NO-NUMBER. OFF: byte-identical, except that rows numbered while it was on
    #: keep printing NO-NUMBER and the reply guard stays for them. Env: PROCEDURE_CRS_FIELDS_ENABLED.
    procedure_crs_fields_enabled: bool = True
    #: Models that REJECT `temperature` (400 "deprecated for this model", measured on
    #: claude-sonnet-5, 2026-09-25). Prefix match on the id, so "claude-opus-5" also covers
    #: claude-opus-5-5. Sonnet 5.5 and Haiku 5.5 refuse any non-default value, and the value
    #: sent is never the default. The API version in use (2023-06-01) bars it only per model.
    claude_models_without_temperature: tuple[str, ...] = (
        "claude-sonnet-5",
        "claude-opus-5",
        "claude-haiku-5",
        "claude-opus-4-7",
        "claude-opus-4-8",
        "claude-fable-5",
        "claude-mythos-5",
    )
    #: The ONLY models still sent `thinking.budget_tokens` (`claude_models.thinking_for`).
    claude_models_with_thinking_budget: tuple[str, ...] = (
        "claude-haiku-4-5",
        "claude-sonnet-4-5",
        "claude-opus-4-5",
        "claude-opus-4-1",
        "claude-opus-4-0",
        "claude-sonnet-4-0",
    )
    #: These models think by default and that output counts inside `max_tokens`, so a short
    #: cap (the reader's 512, the matcher's 200) could be spent before any answer. Theirs is
    #: raised to `claude_min_output_tokens` (`claude_spend.output_cap`; billed by use, and the
    #: budget gate's worst case sees it). Env: CLAUDE_MIN_OUTPUT_TOKENS.
    claude_models_thinking_by_default: tuple[str, ...] = (
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "claude-haiku-5-5",
    )
    claude_min_output_tokens: int = Field(4096, gt=0)
    #: The standards reader's and datasheet reader's model. Empty: `claude_reasoning_model`.
    #: The process environment wins over `backend/.env`. Env: STANDARDS_READER_MODEL.
    standards_reader_model: str = ""
    #: Owner decision, 17 Nov 2026 (#1584 comment 6927034366, pending his confirmation there): online search for rule books we do
    #: not hold (`standards_web_search`). After an AI review, for each rule book it listed as not held, Claude's web search (the
    #: existing Claude lane, no new company or key) is asked for the PUBLIC catalogue entry of that standard: title, latest edition
    #: and year, publisher, one publisher URL, only after the run sent its paper to Claude and declared as carrying the paper. Only
    #: the public name, rebuilt by code, leaves; never document text; the pre-start plan says so. Shown on the page
    #: and the CRS sheet "Rule books not held" as "not verified", never a rule, clause or verdict input. OFF (default): nothing is
    #: asked or created and the page and the CRS file are byte-same. Env: STANDARDS_WEB_SEARCH_ENABLED.
    standards_web_search_enabled: bool = False
    #: The most one review run may spend on that search, worst case reserved before each request (inside the run's USD 15 and the
    #: day and month caps of `claude_spend`). Env: STANDARDS_WEB_SEARCH_USD_PER_RUN.
    standards_web_search_usd_per_run: float = Field(0.50, ge=0)
    #: #1584 (owner decision, 2 Nov): a document uploaded for review joins the Claude approved list by itself
    #: (`claude_auto_approve`), and so does a standard its review cites or that governs it; a blocked hash and the
    #: register file (rule 3) never do: it is blocked by its file name, built in (owner, 12 Nov 2026), so no block file is needed;
    #: `<data_dir>/claude_blocked_hashes.json` also holds files the owner marks (hash or name); one that cannot be read means
    #: nothing carrying a document is sent. It sends nothing by itself: the Claude
    #: lane's own gates stay. OFF: no hook writes and an automatic row does not count; blocks still apply.
    #: Env: CLAUDE_AUTO_APPROVE_REVIEWS_ENABLED.
    claude_auto_approve_reviews_enabled: bool = False
    #: Lock 2 (QA order 1.2, 2 Nov): a DRAFT checklist does not mark the requirements of the standards it cites
    #: "not used". They stay in scope, rule by rule; each verdict carries its own trust label even with
    #: RULE_AUTO_USE off, so an unproven rule is held for the engineer. A signed checklist governs as before. More
    #: rules reach the matcher, inside its existing per-run caps. OFF: as before.
    #: Env: DRAFT_CHECKLIST_KEEPS_STANDARDS_ENABLED.
    draft_checklist_keeps_standards_enabled: bool = False
    #: #805 plan change 6 E (`claude_spend_report`): each review run's spend per step in its record and audit. OFF:
    #: nothing is written. The USD 100 a day does not read this: it always binds (owner, #1584).
    #: Env: CLAUDE_COST_CONTROLS_ENABLED.
    claude_cost_controls_enabled: bool = False
    #: Owner, #1584 (2 Nov 2026, 15:05 PKT): inside one review run the AI clause review step has USD 10 (other steps
    #: `claude_budget_usd_per_step`), and the whole run at most USD 15, its steps together.
    #: Env: CLAUDE_BUDGET_USD_CLAUSE_REVIEW, CLAUDE_BUDGET_USD_PER_RUN.
    claude_budget_usd_clause_review: float = Field(10.0, gt=0)
    claude_budget_usd_per_run: float = Field(15.0, gt=0)
    #: The day cap; it can only narrow the owner's USD 100 (`claude_spend_report.day_cap`). Env: CLAUDE_BUDGET_USD_PER_DAY.
    claude_budget_usd_per_day: float = Field(100.0, gt=0)
    #: Lane 6 (owner order 3 Nov 2026): the AI engineering review pass PROPOSES removals, additions, rewordings and a
    #: document-understanding note; code accepts only what it verifies (`ai_review_proposals`). OFF by default.
    #: Env: AI_ENGINEERING_REVIEW_PASS_ENABLED, AI_ENGINEERING_REVIEW_PASS_ENGINE ("ollama" local, or "claude" only when
    #: every document of the review is on the approved list), AI_ENGINEERING_REVIEW_PASS_TIMEOUT_S.
    ai_engineering_review_pass_enabled: bool = False
    ai_engineering_review_pass_engine: str = "ollama"
    ai_engineering_review_pass_timeout_s: float = 300.0

    #: Agent proof test (#1690, part of #805): a lead reviewer agent loop (`agent_loop`) with tools. OFF by default.
    #: Env: AGENT_REVIEW_ENABLED. Claude calls go only through reader_transport and claude_spend.metered.
    agent_review_enabled: bool = False
    #: Owner order 15 Nov 2026 (rule choice v2): the AI reviewer asks the rules a datasheet can answer, not 37 of 4,418. ON: the
    #: partial-standard gate, "needs a human" rules whose kind AND field the two labelling readers agree on are asked (marked "rule
    #: not yet approved by an engineer"; an AI opinion or a Query at most, never a decision), a rank and a budget per review, and one
    #: grouped point per rule book for the rest. OFF (default): the plan and every request are exactly what they were.
    #: Env: AGENT_REVIEW_RULE_CHOICE_V2_ENABLED. The budgets (rules asked in one review): AGENT_REVIEW_BUDGET_CLAUDE, AGENT_REVIEW_BUDGET_LOCAL.
    agent_review_rule_choice_v2_enabled: bool = False
    agent_review_budget_claude: int = 150
    agent_review_budget_local: int = 40
    #: Hotfix 19c (17 Nov 2026): book selection by our own rule sorting (`equipment_rule_books`, PR #1877). ON: a rule book is kept
    #: for a paper when it holds agreed rules our rule sorting tagged for the paper's equipment (selection method "equipment_rules").
    #: OFF (default): that route keeps and orders no book; every other route, and the rest of #1877, is unchanged. Off because the
    #: older field-name matcher matched single field words to unrelated rules of those books (live update 19a). Env:
    #: EQUIPMENT_RULE_BOOKS_ENABLED.
    equipment_rule_books_enabled: bool = False
    #: Owner order 13, 12 Nov 2026 (point 10): the class "AI verdict, two readers agree" for the AI reviewer. After the first reader
    #: answers, a second reader of a different model family answers the SAME question independently (it never sees the first
    #: answer); a line is of the class only when both verdicts agree, code verified both readers' quotes and no guard objects.
    #: Internal copy only; never a Pass or a Fail. OFF (default): no extra call and the stored lines are exactly what they were.
    #: Switch it on only if 0 clear wrong on the answer key and the planted copies (owner). Env: AGENT_REVIEW_TWO_READER_VERDICT_ENABLED.
    agent_review_two_reader_verdict_enabled: bool = False
    #: Owner orders 12 Nov 2026 ("both engines for every kind of paper"; "fix local review and local model as well"): the AI reviewer
    #: (rule review with its first and second reader) may run on the LOCAL model through `model_transport` only, never Claude, cost
    #: USD 0, nothing leaves the computer. Staged for one big model at a time: the first reader over all items with model A, unload,
    #: then the second reader with model B (a different family, else no "two readers agree"). OFF (default): the Local only choice and
    #: a paper that may not go to Claude get the rule check only, exactly as before. Env: AGENT_REVIEW_LOCAL_ENGINE_ENABLED.
    agent_review_local_engine_enabled: bool = False
    #: The local first reader's model; empty = `answer_model` (the model the app already uses). Env: AGENT_REVIEW_LOCAL_MODEL_A.
    agent_review_local_model_a: str = ""
    #: The local second reader's model; empty = no second reader (lines stay "AI thinks"). Must be of another family than model A.
    #: Env: AGENT_REVIEW_LOCAL_MODEL_B.
    agent_review_local_model_b: str = "glm-4.7-flash"
    #: The CAP (tokens) on the context window asked of the local model on every call of the local AI reviewer: the window is the model's own
    #: context length (read from `/api/show`) or this cap, whichever is smaller; an engine that does not say uses the shared local window
    #: (`local_num_ctx`, 8192). `_b` is for the second reader's model (0 = the same as the first). The memory cost per 1,000 tokens is on the
    #: run's counts (`local_kv_mb_per_1k_first`). Measured 12 Nov 2026: 8,192 fits no request that carries a page of a datasheet and its rule.
    #: Env: AGENT_REVIEW_LOCAL_NUM_CTX, AGENT_REVIEW_LOCAL_NUM_CTX_B.
    agent_review_local_num_ctx: int = 16384
    agent_review_local_num_ctx_b: int = 0
    #: The memory (MB) the local AI reviewer's model and its context window may use together. 0 = this computer's physical memory less 8 GB (read
    #: through the standard library). The run uses the largest window up to the cap that keeps the model plus its context under it, and stops
    #: before loading anything when even the shared window does not fit. Env: AGENT_REVIEW_LOCAL_MEMORY_BUDGET_MB.
    agent_review_local_memory_budget_mb: int = 0
    #: Owner order 13 (lead, 12 Nov): the word "AI verdict: not stated" of the same class. Needs the switch above on too. A second model
    #: of another family reads EVERY page whole and, without seeing the first answer, finds no value; code's own absence search
    #: (`agent_review_absence.prove`) finds none either and every page is read. Never a Fail, never in the contractor copy. OFF: as the
    #: switch above alone. Env: AGENT_REVIEW_TWO_READER_ABSENCE_ENABLED.
    agent_review_two_reader_absence_enabled: bool = False
    #: Owner order 13 (lead, 12 Nov): the class "Not checked on this paper" (word "Needs a drawing or a calculation"). Needs the first
    #: switch on. A line whose first-reader reason code is `needs_drawing_or_calc` and which a second reader of another family, asked
    #: independently, also finds cannot be checked on this paper, both clause quotes verified, leaves the Queries for the sheet of lines
    #: that are not item rows. Never a decision, never in the contractor copy. OFF: as the first switch alone.
    #: Env: AGENT_REVIEW_TWO_READER_OTHER_PAPER_ENABLED.
    agent_review_two_reader_other_paper_enabled: bool = False
    #: K1b (12 Nov 2026): the GENERAL review of a procedure or contract ALSO asks the held rules of its paper kind (the kinds whose
    #: row in `reference/kind_review_table.json` is `rule_and_general`) through the same first reader, quote check and second
    #: reader as the datasheet review, then runs the general parts (checklist, paper against itself, project papers, comments).
    #: Needs the AI reviewer on. OFF (owner, 11 Nov 2026: procedure and contract rule lines were mostly wrong when the paper was
    #: silent; switch on only after a scored run): the general review runs alone, as before. Env: AGENT_REVIEW_GENERAL_RULES_ENABLED.
    agent_review_general_rules_enabled: bool = False
    #: The AI reviewer's OWN engine (owner, 12 Nov 2026: "ONLY the new AI reviewer uses Claude"), named like its siblings
    #: (`match_engine`, `crs_ai_wording_engine`, ...). "ollama" (default): the reviewer's Claude lane is closed. "claude":
    #: the lane opens for the AI reviewer (rule review and general review) under REASONING_PROVIDER=per_task or claude, with
    #: both egress flags and a key; the approved-document list and the USD caps still apply on every call. Under
    #: REASONING_PROVIDER=ollama it changes nothing (the master switch is checked first). Env: AGENT_REVIEW_ENGINE.
    agent_review_engine: str = "ollama"
    #: The chat's OWN engine (owner, 12 Nov 2026: "selecting local and Claude both models"), named like its siblings. It only
    #: says whether Claude MAY BE OFFERED in chat under REASONING_PROVIDER=per_task; the reader still picks per request, and a
    #: request that does not say "claude" stays local. "ollama" (default): chat stays local under per_task, exactly as before.
    #: "claude": the picker offers Claude; with no document selected a question sends no document content, with documents
    #: selected only those documents' passages go (per-request consent, the block list and the USD caps still apply on every
    #: call). Under REASONING_PROVIDER=claude it changes nothing (as before); under ollama nothing leaves, whatever this says.
    #: It is NOT a review engine: it never bars a review's local engine. Env: CHAT_MODEL_ENGINE.
    chat_model_engine: str = "ollama"
    #: Owner decision 12 Nov 2026 (#1584, comment 6820183348): "No new kind goes live until scored against a key." A kind not
    #: with `scored` false in the kind table is NOT offered for Claude or the AI review while this is False (default): the
    #: Review plan says so and runs the rule check on the local model. True = offered, every line marked a draft.
    #: Env: REVIEW_UNSCORED_KINDS_FOR_CLAUDE_ENABLED.
    review_unscored_kinds_for_claude_enabled: bool = False
    #: Owner, 12 Nov 2026: the redesigned review page (SPEC: one list of points, a decision on each, the proposed review code, signing
    #: that waits for every point). OFF (default): the old page stays; the sign route (`/crs/issue`) asks nothing new. ON: it also
    #: refuses while any point is undecided. The lead switches it on live, tests it, and shows the owner. Env: REVIEW_PAGE_V2_ENABLED.
    review_page_v2_enabled: bool = False
    #: Owner order, 16 Nov 2026: "Old CRS download without the count line ... hide it behind a switch (off) so only the new one-CRS
    #: file is offered. Do not delete code." The older per-review files (`GET /api/reviews/runs/{id}/crs` and the AI review's stored
    #: `GET /api/reviews/runs/{id}/agent/crs`) do not state "N points reviewed, N in this file" (completeness rule 2). OFF (default):
    #: while the redesigned page is on, those two routes refuse with a plain sentence and the page does not offer them; the one CRS
    #: of the paper is the file. ON: served and offered byte-for-byte as before. While the redesigned page is off there is no one-CRS
    #: file, so the older files stay offered whatever this says (`crs_copy_words.old_file_offered`). Env: OLD_CRS_DOWNLOAD_ENABLED.
    old_crs_download_enabled: bool = False
    #: Owner, 12 Nov 2026 (ONE REVIEWER, STATE section 37): the AI review job runs the old rule check's code comparisons as a calculator step before
    #: its first reader call (`agent_review_calculator_run`): a stored datasheet fact against a numeric rule, and the approved checklist, as lines
    #: "Proven by code" only with a compared value and both quotes found by code. Needs the AI reviewer on; off (default): the job is byte-for-byte
    #: what it was. Env: AI_REVIEW_CALCULATOR_ENABLED.
    ai_review_calculator_enabled: bool = False
    #: Owner, 12 Nov 2026 (the review code of the redesigned page). N > 0: when the engineer has KEPT at least N AI "not met" points
    #: (two-reader verdicts and one-reader views, never a code-proven Fail) on mandatory ("shall") rules, the proposed code is
    #: "Rejected / Revise and Resubmit", with the count in the reason line. 0 (default) = OFF: those points propose at most
    #: "Approved with Comments" until a company engineer states the practice. A KEPT code-proven Fail on a "shall" rule always
    #: proposes the rejection, whatever this says. Env: REVIEW_CODE_RESUBMIT_AT_KEPT_MANDATORY_NOT_MET.
    review_code_resubmit_at_kept_mandatory_not_met: int = 0
    #: Owner order 13, C4 (12 Nov 2026): before the AI reviewer closes a line as "the paper does not state this", a second,
    #: different model reads the whole stored text of the page(s) where the field would stand (per silent line at most 1 re-read, 1 lead re-ask, the normal second opinion and the context check of a Fail
    #: line, same spend reservation and caps); a quote that code verifies on that page is decided again by the same gate.
    #: OFF by default; the lead turns it on after a paid trial shows no wrong answer. Env: AGENT_REVIEW_REREAD_SILENT_ENABLED.
    agent_review_reread_silent_enabled: bool = False
    #: Owner order 13, point E (12 Nov 2026, steady results): when the WHOLE request to a reader is byte-identical to one an earlier
    #: finished run of the AI reviewer already got a complete, readable answer to (same pages, rule texts, items, model, token limit and
    #: prompt version), that first answer is used again and no call is made (USD 0). Only the reader's raw answer is reused: the quote
    #: check, the guards, the second readers and the class rules run again on it. The answers are kept in the app database (table
    #: `agent_review_answer`, local only; the database backup covers it). OFF (default): nothing is read or written and a run is exactly
    #: as before. A run can ask for fresh answers (`fresh` on the start route, `--fresh` in the trial script). Env: AGENT_REVIEW_REUSE_ANSWERS_ENABLED.
    agent_review_reuse_answers_enabled: bool = False
    # order 14 lane C
    #: Order 14 lane C (16 Nov 2026): rule choice asks a book that reference/kind_books.json lists WITH CLAUSES for the paper's kind
    #: (and equipment type) only in those clauses; the rest are left out as "this part of the book does not govern this equipment".
    #: The same file is what gate G2 reads, so the two never disagree. Needs correct clause labels: keep it off until the book is
    #: re-extracted with CHUNKER_VERSION 12. OFF (default): no rule is left out by a clause limit. Env: KIND_BOOK_CLAUSE_LIMIT_ENABLED.
    kind_book_clause_limit_enabled: bool = False
    # order 14 lane E
    #: One upload for the whole app (owner, 16 Nov 2026): a file uploaded on any page gets a SUGGESTED kind AND a SUGGESTED role
    #: (`document_kind.suggest_kind_and_role`), stored in the kind row's evidence, never in `document_role`, so a suggestion never
    #: counts for the Claude approved list; a person confirms or changes it. The review page also lists contract documents. OFF
    #: (default): every upload page, route and list is byte-same. Env: UPLOAD_ROLE_SUGGESTION_ENABLED.
    upload_role_suggestion_enabled: bool = False
    # order 14 general review (aim_review)
    #: Owner's ONE ORDER (18 Nov 2026): the ONE Review button runs the general review (`app.aim_review`) for every kind of paper.
    #: THE ONE WAY BACK. False (default): the button runs the general review; the old engine (rule check + old AI reviewer) queues
    #: nothing and its screens are hidden. True: everything is exactly as before the general review and it is not offered.
    #: Read only through `aim_review_gate`. Env: REVIEW_OLD_ENGINE_ENABLED.
    review_old_engine_enabled: bool = False
    #: The general review's whole-paper check (S4b, `aim_review.answered`): a line on no held rule that the paper answers on some
    #: page is kept on All points with its reason and not sent. Code proves only that the quote stands on its page, not that it
    #: answers the comment, so it is OFF by default; the lead turns it on in the live switches only if a scored run says better.
    #: Env: AIM_ANSWERED_CHECK_ENABLED.
    aim_answered_check_enabled: bool = False
    #: The general review run's own meter, USD: the run stops before a call whose worst case would cross it. Refused above 15
    #: (the per-run cap of CLAUDE.md rule 1). Env: GENERAL_REVIEW_MAX_USD_PER_RUN.
    general_review_max_usd_per_run: float = Field(5.0, gt=0, le=15.0)
    #: The model of the general review's identify, select, checklist and judge steps. Env: GENERAL_REVIEW_LEAD_MODEL.
    general_review_lead_model: str = "claude-sonnet-5-5"
    #: The model of the attack on a new checklist. Env: GENERAL_REVIEW_STRONG_MODEL.
    general_review_strong_model: str = "claude-opus-5-5"
    #: Local only: the local model of a step, when it is not the one local default (ANSWER_MODEL). "step=model" pairs, comma
    #: separated; steps: name, choose, checklist, attack, judge, second reader, editor (e.g. "judge=qwen3.5:9b"). Empty: every step
    #: on the default. The run record names the model the engine reported for each call. Env: GENERAL_REVIEW_LOCAL_STEP_MODELS.
    general_review_local_step_models: str = ""
    #: THE WAY BACK for Local only on the general review (planner 26 Nov 2026 03:35, A3). On (default): Local only runs the
    #: general review on the local model (nothing leaves this computer, USD 0, labelled as not yet scored). Off: Local only is
    #: refused before the start, as before the local route, and a queued local run stops before it loads a model.
    #: Env: GENERAL_REVIEW_LOCAL_ENABLED.
    general_review_local_enabled: bool = True
    #: CLAUDE THROUGH MCP (owner, 30 Nov 2026, #1584): with this on, a general review whose plan puts it on Claude is answered by
    #: a Claude app connected to this computer's MCP server (`aim_review.host_model`, `scripts/mcp_review_server.py`), not by the
    #: Claude API: no API call is made and USD 0 is booked. The same list shown before the start, the same send gate
    #: (`claude_approved.refusal`: the block list, the listed documents, contracts) and the same code checks apply. OFF by
    #: default: this is the way-back switch of this one lane. Env: AIM_MCP_HOST_ENABLED.
    aim_mcp_host_enabled: bool = False
    #: CLAUDE-ONLY REASONING (owner requirement, 16 Dec 2026: "Claude-only reasoning is now an explicit owner requirement across the
    #: entire application, not just TQ/CFC."). OFF (default): every AI REASONING step runs on Claude through the Claude app connected
    #: to this computer (`claude_only`, `claude_host.HostProvider`, the same send gate; no Claude API call, USD 0); when the app is
    #: away the work WAITS and says so, and goes on when it reconnects; the local model never answers in its place; "Local only" is
    #: refused before the start. The local model keeps only non-reasoning work (text and OCR extraction, search embeddings).
    #: RETIRED (owner's newest requirement, 16 Dec 2026: no local reasoning fallback): ON has NO effect; it is still read so an old
    #: .env loads, and `claude_only.local_allowed` logs "ignored: reasoning runs on the Claude app". Env: LOCAL_REASONING_ENABLED.
    local_reasoning_enabled: bool = False
    #: THE QUOTE SUPPORT READER (2 Dec 2026: a sent comment quoted the clause that states what it asked the contractor to state;
    #: code proves only that a quote stands on its page). On the connected Claude app lane only (USD 0), after the editor: each
    #: sent line's claim, quote and the quote's own sentence; "not" is noted, retried once, and held for the engineer if the
    #: retry fails. It only marks or holds. The same switch lets the whole-paper check hold (never take off) a plain "state it"
    #: comment that its own page answers (`answered.request_only`). ON; this is the way back. Env: AIM_QUOTE_SUPPORT_ENABLED.
    aim_quote_support_enabled: bool = True
    #: AUTOMATIC ON THE CONNECTED CLAUDE APP CARRIES THE CONSENT (owner, #1584, 1 Dec 2026 21:43 and 21:45 PKT, repeated 2 Dec 2026):
    #: through MCP every library document the person may open may go, contracts and unscored kinds included, so Automatic on
    #: that lane no longer refuses them and records the same consent as the explicit choice of Claude. The block list and the
    #: person's access still decide; the Claude API keeps every older limit. ON from that decision; the way-back switch.
    #: Env: AUTOMATIC_MCP_CONSENT_ENABLED.
    automatic_mcp_consent_enabled: bool = True
    #: ONE SEARCH OVER EVERY CONTRACT (owner, 2 Dec 2026): a technical query's evidence searches the contracts the person may read
    #: TOGETHER (one dense + keyword pool, one rerank, then grouped per document), not one search per contract (about 90 per question
    #: item once the contract was split into its parts). Each document keeps its own best passages (`fair_share`). Off: one search per
    #: contract, as before. Env: TQ_CONTRACTS_ONE_SEARCH_ENABLED.
    tq_contracts_one_search_enabled: bool = True
    #: Seconds a review step waits for the connected Claude app to answer before the run stops with "host_timeout".
    #: Env: AIM_MCP_HOST_TIMEOUT_SECONDS.
    aim_mcp_host_timeout_seconds: int = 1200
    #: A HARD TIME LIMIT PER STEP (owner, 7 Dec 2026: "one document can never freeze the server again"). A general review runs in
    #: its own child process (`aim_review_child`), so a step stuck in pure Python cannot starve the server's request threads; the
    #: review worker waits on it, relays its progress, stops it at a step's limit (below) and stops it at once on Cancel. ON; this is
    #: the way back (off: the review runs inside the server process, as before). Env: AIM_REVIEW_CHILD_PROCESS_ENABLED.
    aim_review_child_process_enabled: bool = True
    #: Minutes each step of a general review may take (wall clock) before the review is stopped as a failed step. Time while a step
    #: waits for the connected Claude app or the local model gate is not counted (each wait has its own limit). Measured:
    #: whole reviews took 7 to 30 minutes, the judge most of it. Env: AIM_STEP_MINUTES_<STEP>.
    aim_step_minutes_read: float = 15
    aim_step_minutes_name: float = 20
    aim_step_minutes_checklist: float = 45
    aim_step_minutes_judge: float = 180
    aim_step_minutes_counts: float = 30
    #: A question set's answers (`aim_review.question_set`): the step stops itself at HALF this limit (its unanswered rows say so)
    #: so the review's process is never stopped by it and no line of the run is lost; the full limit stays the hard backstop.
    aim_step_minutes_questions: float = 60
    #: THE LEARNER, v1 (planner 26 Nov 2026 16:03): a comment an engineer rejected before on the same rule and kind of paper is
    #: moved to the team-only "Rejected before" section with its note, not raised again (`aim_review_learner`). OFF until a
    #: scored read says it helps. Env: LEARNER_REJECTED_BEFORE_ENABLED.
    learner_rejected_before_enabled: bool = False
    #: THE SHARED CLAUDE MCP ADAPTER (owner, master package 007, 1 Dec 2026: "connect TQ/CFC to Claude through MCP"): a technical
    #: query's Claude draft is written by the Claude app connected to this computer (`app/claude_host.py`), USD 0, through the same
    #: query consent record and send gate; needs AIM_MCP_HOST_ENABLED too. ON by default from the owner's WORK PACKAGE 007
    #: AUTHORIZATION (1 Dec 2026, CLAUDE.md rule 1); this is its way-back switch. Env: TECHNICAL_QUERY_MCP_ENABLED.
    technical_query_mcp_enabled: bool = True
    #: The same adapter for Chat (milestone 3; it also reaches the Analysis Hub's summary of several documents, which uses
    #: chat's engine; Stop ends a waiting request). ON by default from the same authorization; the way-back switch.
    #: Env: CHAT_MCP_ENABLED.
    chat_mcp_enabled: bool = True
    #: A technical query's attachment pictures read once by the connected Claude app on a background line, for its Claude-app
    #: replies (owner, 1 Dec 2026, WORK PACKAGE 007 AUTHORIZATION, purpose 2; `technical_query_pictures`). Needs the query lane
    #: above. The way-back switch of this one use. Env: TECHNICAL_QUERY_PICTURES_ENABLED.
    technical_query_pictures_enabled: bool = True
    #: The poll also looks at the new mails of the inbox that lack the chosen label: one that names a TQ, a CFC or a letter is taken in, any other
    #: from a person is said on the page (owner, 25 Dec 2026: "fix this problem"; `gmail_inbox_look`). The way-back switch.
    #: Env: GMAIL_INBOX_LOOK_ENABLED.
    gmail_inbox_look_enabled: bool = True
    #: How replies to technical queries and CFCs are approved (owner, 22 Dec 2026): an administrator picks Individual (today),
    #: Bulk (several waiting replies approved in one action, one audit row each) or Optional (the reply file may be produced
    #: before approval, marked "DRAFT: not approved by COMPANY"). `technical_query_approval`. Off: Individual only, the new
    #: routes refuse, files as before. The way-back switch. Env: TQ_APPROVAL_MODES_ENABLED.
    tq_approval_modes_enabled: bool = False
    #: The approved reply written into the contractor's own Word or PDF form, shown in the app and downloadable, and a ready reply
    #: email file (owner, 22 Dec 2026; `technical_query_return`). Local only; nothing is sent. The way-back switch: off = only the
    #: generated letter, as before. Env: TECHNICAL_QUERY_RETURN_FORM_ENABLED.
    technical_query_return_form_enabled: bool = True
    #: The ready-to-send reply email FILE (.eml) of an approved reply, for the engineer's own mail program (owner order 14, 22 Dec 2026;
    #: `technical_query_eml`): To the original sender only, no Cc or Bcc, the clean letter as body, the filled form attached. The app
    #: sends nothing (no Gmail sending, no socket). On by default (owner, 23 Dec 2026: "Prepare email" is part of the finished page); the way-back
    #: switch. Env: TQ_EML_EXPORT_ENABLED.
    tq_eml_export_enabled: bool = True
    #: A TEST copy of an approved reply sent by the app to the connected mailbox the query was imported from (owner, 26 Nov 2026) or to
    #: the one test address an administrator stored (owner, 22 Dec 2026; empty by default), `technical_query_send`: no other To, never a
    #: Cc or Bcc, refused in code. Needs TECHNICAL_QUERIES_ENABLED and a separate Google consent for that mailbox. Off by default; the
    #: way-back switch of this one egress lane. Env: TECHNICAL_QUERY_TEST_SEND_ENABLED.
    technical_query_test_send_enabled: bool = False
    #: A finished query reply is sent by itself to the ONE address of COMPANY's own engineer an administrator stored, for a check (owner, 25 Dec 2026:
    #: "YES"; `technical_query_check_mail`). Nothing goes out before an administrator stores the address and switches it on in the app. The way-back
    #: switch. Env: TECHNICAL_QUERY_CHECK_MAIL_ENABLED.
    technical_query_check_mail_enabled: bool = True
    #: The reply the app wrote to a contractor's letter goes the same way to the same one address (owner, 25 Dec 2026: "same thing for letters";
    #: `letter_check_mail`), only while the check mail above is switched on in the app. The way-back switch. Env: LETTER_CHECK_MAIL_ENABLED.
    letter_check_mail_enabled: bool = True
    #: An e-mail file holding three or more query forms gives each form its own query with its own pages (22 Dec 2026: 20 forms were
    #: kept as one query; `technical_query_bundle`). Local only. The way-back switch. Env: TECHNICAL_QUERY_BUNDLE_SPLIT_ENABLED.
    technical_query_bundle_split_enabled: bool = True
    #: A new query reply of the connected Claude app is given back to it once, with what code found in it (a needed point only in the
    #: notes, a sentence that leans on its quote, too many words); code decides whether the second text is used
    #: (`technical_query_second_look`, 23 Dec 2026). The way-back switch. Env: TECHNICAL_QUERY_SECOND_LOOK_ENABLED.
    technical_query_second_look_enabled: bool = True
    #: The connected Claude app looks once for the source of each sentence of a query reply that shows none, and the same quote check decides
    #: (`answer_sourcing`, 23 Dec 2026). The way-back switch. Env: TECHNICAL_QUERY_FIND_SOURCES_ENABLED.
    technical_query_find_sources_enabled: bool = True
    #: The connected Claude app is asked once whether each rule a query reply decides by is written for this case; code checks the words it shows
    #: (`technical_query_rule_fit`, 23 Dec 2026). The way-back switch. Env: TECHNICAL_QUERY_RULE_FIT_ENABLED.
    technical_query_rule_fit_enabled: bool = True
    #: A new query reply of the connected Claude app is decided first (which papers fit, conflict, duty, cost, answer), then written from those
    #: decisions only (`technical_query_decide`, 23 Dec 2026). The way-back switch. Env: TECHNICAL_QUERY_DECIDE_FIRST_ENABLED.
    technical_query_decide_first_enabled: bool = True
    #: Code's own look whether a paper a query reply misses is truly not held (`technical_query_complete.truly_not_held`, 23 Dec 2026): then the note holds nothing.
    #: Off: such a point stays a thing for the engineer to look at. On once no held paper is called not held. Env: TECHNICAL_QUERY_NOT_HELD_LOOK_ENABLED.
    technical_query_not_held_look_enabled: bool = False
    #: Owner order, 2 Dec 2026: every library page that is mainly a drawing or sketch (a PDF page drawn as lines, a picture covering
    #: the page, a page with no text; a Word file's pictures) is read as a picture by the connected Claude app at ingestion and in
    #: idle time (`drawing_pictures`), through the app's own send gate and a consent record, never the Claude API (USD 0); the
    #: readings are stored with their pages for chat, queries and reviews. Needs AIM_MCP_HOST_ENABLED. The way-back switch.
    #: Env: LIBRARY_PICTURES_ENABLED.
    library_pictures_enabled: bool = True
    #: Owner, 2 Dec 2026: "Do the full back-fill only after the Sunday allowance reset, unless I add usage." The AUTOMATIC lines of
    #: `drawing_pictures` (a new upload queued at ingestion, the idle back-fill of the library) run only with this on; off, pages are
    #: read only on an administrator's "read drawing pages now" (one document, or chosen pages). Env: LIBRARY_PICTURES_AUTO_ENABLED.
    library_pictures_auto_enabled: bool = False
    #: AGENTIC INVESTIGATION of a technical query (owner's permanent direction, 2 Dec 2026): before a Claude-app reply with nothing
    #: ticked, the connected app searches, reads whole clauses, follows document numbers, looks at earlier approved replies and
    #: challenges its own points, in a bounded loop of requests (`technical_query_agent`). Needs the query lane above. The way-back
    #: switch. Env: TECHNICAL_QUERY_AGENT_ENABLED.
    technical_query_agent_enabled: bool = True
    #: A new TQ / CFC reply is written by one Claude session that opens the papers itself (`technical_query_direct`, 24 Dec 2026: 7 of 9 weak queries
    #: right, 1 the way before). The way-back switch: off, the look-through and the decide-first reply above. Env: TECHNICAL_QUERY_DIRECT_ENABLED.
    technical_query_direct_enabled: bool = True
    #: The decisions of such a reply are listed, compared by code and attacked by a second reader before it is stored
    #: (`technical_query_second_reader`, 26 Dec 2026). The way-back switch. Env: TECHNICAL_QUERY_SECOND_READER_ENABLED.
    technical_query_second_reader_enabled: bool = True
    #: Two second readings side by side, their points joined (27 Dec 2026: one reading found other points from run to run and missed a safety line that
    #: it had found before). The way-back switch: false reads once. Env: TECHNICAL_QUERY_TWO_SECOND_READERS_ENABLED.
    technical_query_two_second_readers_enabled: bool = True
    #: Four second readings side by side instead of two (28 Dec 2026), each with a field of its own. Off until a whole run is
    #: better than two: the first one was not. Needs the switch above. Env: TECHNICAL_QUERY_FOUR_SECOND_READERS_ENABLED.
    technical_query_four_second_readers_enabled: bool = False
    #: Code lays each clause the letter cites whole, and the bid answers that name its drawings, before the second readers and the second writing, and
    #: names what that writing added (27 Dec 2026). Off until a whole run is better with it. Env: TECHNICAL_QUERY_WHOLE_CLAUSES_ENABLED.
    technical_query_whole_clauses_enabled: bool = False
    #: The second writing gives only its changes, and the program puts them into the first letter; every other word stays (`technical_query_changes`,
    #: 28 Dec 2026). Off until it is measured better than writing the letter again. Env: TECHNICAL_QUERY_CHANGES_ONLY_ENABLED.
    technical_query_changes_only_enabled: bool = False
    #: Before the letter, what is asked is listed and two sessions side by side collect the whole rule and what changes it on a sheet that code checks;
    #: the writer decides from it (`technical_query_sheet`, 27 Dec 2026). Needs the second reader. Off until it is measured better than the way
    #: above on the same queries. Env: TECHNICAL_QUERY_SHEET_ENABLED.
    technical_query_sheet_enabled: bool = False
    #: Where a TQ / CFC reply could decide otherwise, a fresh session that is not told which answer the letter uses picks by the clause, and that
    #: pick goes back whether it asks more or less (owner, 27 Dec 2026). Needs the second reader. Off until measured on stored replies.
    technical_query_chooser_enabled: bool = False
    #: THE ASSISTANT AS AN ANALYST (owner, 25 Dec 2026): a question in the side panel that code cannot count is answered by one Claude session that reads
    #: every contractor question the person may see and opens the papers itself (`chat_analyst`). Same send gate, USD 0. The way-back switch: off, such a
    #: question goes to Chat's own ways as before. Env: ASSISTANT_ANALYST_ENABLED.
    assistant_analyst_enabled: bool = True
    # how long Claude thinks over a plain question about the papers ("high", "medium" or "low"): chosen by a timed trial on real papers
    assistant_papers_effort: str = "high"
    #: EVERY MORNING BY ITSELF (owner, 25 Dec 2026, asked how the insight is updated daily; `morning`): once a day after 07:00 PKT the public news is
    #: looked up and the Dashboard's readings are made again when something changed. The way-back switch. Env: ASSISTANT_MORNING_ENABLED.
    assistant_morning_enabled: bool = True
    #: WHAT THE ASSISTANT LEARNED (owner, 25 Dec 2026; `learned`): corrections in use go with later questions. The way back: off, none is given or taken.
    assistant_learning_enabled: bool = True
    #: WHAT CORRECTED REPLIES TEACH THE WRITER (owner, 27 Dec 2026; `company_lessons`): approved TQ, CFC and letter replies that a person changed, checked
    #: against their clause, as examples. The way-back switch. Env: COMPANY_LESSONS_ENABLED.
    company_lessons_enabled: bool = True
    #: A MICROPHONE BESIDE THE QUESTION BOX (owner, 25 Dec 2026; `heard`): speech read by this Mac's own on-device tool, the words shown before they
    #: are sent. Shown only where the computer has that tool. The way-back switch. Env: ASSISTANT_VOICE_ENABLED.
    assistant_voice_enabled: bool = True
    #: PUBLIC NEWS OF THE PROJECT (owner, 25 Dec 2026; `project_news`): words an administrator typed are searched on the public web by the Claude
    #: program on the subscription (USD 0), with no paper given. Without words nothing is searched. Way-back switch. Env: PROJECT_NEWS_ENABLED.
    project_news_enabled: bool = True
    #: THE PROJECT IN 3D ON THE DASHBOARD (owner, 27 Dec 2026; `project_view`): a concept picture from the data folder, for administrators and whom
    #: they tick. Without the file there is no card. The way-back switch. Env: PROJECT_3D_VIEW_ENABLED.
    project_3d_view_enabled: bool = True
    #: WHO ASKS WHOM (IQ benchmark diagnosis, 16 Dec 2026; `technical_query_direction`): when a query's number does not say whether
    #: it is a contractor's TQ / CFC to COMPANY or another party's interface query, the connected Claude app reads it (its own step,
    #: inside the reply's lane and send gate) before the reply is drafted, and the reply frame follows. Off: the number decides, else
    #: the contractor frame, as before. Needs the query lane above. The way-back switch. Env: TECHNICAL_QUERY_DIRECTION_AI_ENABLED.
    technical_query_direction_ai_enabled: bool = True
    #: Minutes one investigation may take before the reply is written from what was found. Env: TECHNICAL_QUERY_AGENT_MINUTES.
    technical_query_agent_minutes: int = 15
    #: AGENTIC CHAT (owner priorities 1 and 7, 2 Dec 2026): in Chat with Claude chosen and the Claude app connected (chat's MCP lane
    #: above), a question that needs several documents is investigated by the same loop as a technical query (`agentic_rag`,
    #: `chat_agentic`): search, whole clauses, documents by number, pages, a challenge; every quote checked by code, one correction.
    #: Only documents the person may read (the picked ones when they picked), never the Claude API. The way-back switch: off, chat
    #: is exactly as before. Env: CHAT_AGENTIC_ENABLED.
    chat_agentic_enabled: bool = True
    #: GOALS FIRST (owner, 6 Dec 2026: rules label a result, never block it): a chat question whose closest passages are a weak fit
    #: is no longer refused before any model reads them; on the generated tier the passages go to the model and the answer is
    #: labelled "AI reading, to be checked" with what was not found in the held documents (`answer.WEAK_MATCH_NOTICE`). The
    #: way-back switch: off, a weak fit is refused as before. Env: CHAT_WEAK_MATCH_ANSWER_ENABLED.
    chat_weak_match_answer_enabled: bool = True
    #: The chat investigation's search also searches the held standards the person may read, by subject (a contract table can
    #: crowd every standard out of one ranked search). Only an intersection with the investigation's readable set; the send gate
    #: is unchanged. The way-back switch: off, one search as before. Env: CHAT_STANDARDS_BY_SUBJECT_ENABLED.
    chat_standards_by_subject_enabled: bool = True
    #: W18 (e): a request to SEE a drawing, P&ID or figure is answered with the original page picture (the existing access-checked page
    #: image route) and the document and page named, never an AI sketch of it (`chat_original_pages`). Local only, nothing leaves the
    #: machine. The way-back switch: off, the answer is written as before. Env: CHAT_ORIGINAL_PAGES_ENABLED.
    chat_original_pages_enabled: bool = True
    #: W19: Gantt charts and timelines in a chat answer (a ```gantt or ```timeline block of JSON, `chat_gantt`): code works out the
    #: missing dates, the float and the critical path, and looks for every stated date in the cited passages; local code only, no AI
    #: step of its own and nothing new leaves the machine (the chat prompt only names the block). The way-back switch: off, such a
    #: block is not drawn and the prompt does not offer it. Env: CHAT_GANTT_ENABLED.
    chat_gantt_enabled: bool = True
    #: Goal 6, 16 Dec 2026: arithmetic in a chat answer checked by code (a ```calc block of JSON, `chat_calc_check`): every chat lane
    #: (the connected Claude app, the Claude API, the local model) is told the same instruction; code works every item out again
    #: exactly and records agree / differ / not checked keyed by the block's hash. The AI's words are never changed. Local code only,
    #: no AI step of its own; nothing new leaves the machine. The way-back switch: off, no lane is told and a ```calc fence stays the
    #: characters it was. Env: CHAT_CALC_CHECK_ENABLED.
    chat_calc_check_enabled: bool = True
    #: W19 P9-1: ONE declarative visual grammar for chat answers (a ```visual block of JSON, `visual_spec`, schema in
    #: contracts/visual_spec_v1.json): the AI writes data, code validates it, works out every sum, bin, stack and share
    #: (`chat_visual_calc`), checks the stated numbers against the cited passages and the screen draws it as SVG; a block that
    #: cannot be drawn becomes a table of its data, and an old chart the short-label rule would drop is carried over and labelled.
    #: Local code only, no AI step, nothing leaves the machine. The way-back switch: off, a ```visual block is left out and old
    #: ```chart / ```diagram blocks are handled exactly as before. Env: CHAT_VISUAL_GRAMMAR_ENABLED.
    chat_visual_grammar_enabled: bool = True
    #: W19 P9-2: the shape of a chat answer is Claude's. ONE visual instruction (`visual_spec.PROMPT`) on every chat route that
    #: writes an answer; the investigation's `finish` (and the connected app's reply) carries visuals as data (`visuals`), turned
    #: into ```visual blocks by code before the checks (the self-challenge round runs on every answer, as before); earlier answers keep their line
    #: breaks in the history; the whole-contract synthesis answers the question asked. Prompt change only (the same AI calls): no new
    #: lane, nothing new leaves the machine. The way-back switch: off, every prompt is exactly as before.
    #: Env: CHAT_ANSWER_SHAPE_ENABLED.
    chat_answer_shape_enabled: bool = True
    #: W19 P9-3 (owner decision of 8 Dec 2026, #1584 comment 7495368291): a chat answer is labelled per section with one of eight
    #: evidence classes (`answer_sections`) instead of having its unchecked sentences removed. Code checks the evidence-bound classes
    #: (quote on the page, figures on the cited page, clause numbers in the cited source) and relabels a section that fails
    #: "unverified, needs confirmation", never deleting it; a failed quote or reference is never shown. Chat only (Claude-first,
    #: the investigation, a rewrite); technical-query and review checks unchanged. Prompt and local check only: no new lane, nothing
    #: new leaves the machine. The way-back switch: off, every chat answer is checked and prompted exactly as before.
    #: Env: CHAT_EVIDENCE_LABELS_ENABLED.
    chat_evidence_labels_enabled: bool = True
    #: W18 (PR 3): a question over the WHOLE contract collection, nothing picked, is investigated in batches through the connected Claude
    #: app only (USD 0), every contract document the person may read in one batch or another, with the coverage counted by code
    #: (`chat_contracts`). The way-back switch: off, such a question is investigated as before. Env: CHAT_CONTRACT_SWEEP_ENABLED.
    chat_contract_sweep_enabled: bool = True
    #: A contract-collection answer states a quoted fact once; a repeat of the same source and words later in the answer becomes a bare
    #: [Sn] (the source stays), and every document of a batch has its best passages handed to the app first (`chat_contracts`).
    #: The way-back switch: off, the answer is written as before. Env: CHAT_CONTRACT_SWEEP_TIDY_ENABLED.
    chat_contract_sweep_tidy_enabled: bool = True
    #: W19 P4: the whole-contract sweep first READS every contract document part by part (about 100,000 characters a request), through
    #: the connected Claude app only (USD 0), and stores a quote-checked note per part and document version for later questions
    #: (`contract_reader`). The way-back switch: off, the sweep searches as before. Env: CONTRACT_SECTION_READER_ENABLED.
    contract_section_reader_enabled: bool = True
    #: W18 (f): a short follow-up that points back ("show me the second one", "that drawing") is resolved to an item of the previous answer
    #: by code (`chat_reference`), local, no AI step. The way-back switch: off, such a message is routed exactly as before.
    #: Env: CHAT_FOLLOWUP_REFERENCES_ENABLED.
    chat_followup_references_enabled: bool = True
    #: W19: a chat keeps its conversation. Through the connected Claude app (MCP), Claude mode with nothing picked gives the model the
    #: earlier turns over the person's whole current read access (re-checked each turn; blocked files and withdrawn grants hide a turn),
    #: each document they carry declared to the send gate; and ONE small intent step on the turn's own engine (the app, the Claude API
    #: only when Claude is chosen, else the local model) reads whether a message works on the previous answer (a chart, a Gantt chart,
    #: a table, simpler, the original drawing) so it reuses that answer and its sources instead of asking for @ (`chat_continuation`).
    #: The way-back switch: off, chat is exactly as before. Env: CHAT_CONTINUATION_ENABLED.
    chat_continuation_enabled: bool = True
    #: W19 F2: chat uses the person-confirmed project facts (`chat_project_facts`): the current date facts of the collections the person
    #: may read go to the model as a labelled block beside the conversation (the connected Claude app, declared to the send gate, and
    #: the local model; never the Claude API), when the intent step reads the message as about dates or no step answered; code works
    #: out "N calendar days from the <fact>" and a Gantt date from a fact is an owner assumption. The way-back switch: off, chat is
    #: exactly as before. Env: CHAT_PROJECT_FACTS_ENABLED.
    chat_project_facts_enabled: bool = True
    #: The client's deliverables register may go to the connected Claude app (owner, #1584, 1 Dec 2026 21:45 PKT: "The register
    #: block is lifted"); never to the Claude API; owner-marked files stay blocked. The way-back switch. Env: CLAUDE_APP_REGISTER_ALLOWED.
    claude_app_register_allowed: bool = True
    #: Every uploaded document is checked for project correspondence: a TQ, CFC, IQ or letter is recognised with its number and reply
    #: state, an open TQ / CFC joins the work queue once per number, and a number an administrator held out stays out of search
    #: (owner, 2 Dec 2026: permanent ingestion; `correspondence_store`). The way-back switch. Env: CORRESPONDENCE_RECOGNITION_ENABLED.
    correspondence_recognition_enabled: bool = True
    #: Tags on a drawing with where they stand (owner's multimodal direction, 2 Dec 2026; `drawing_tags`): equipment, instrument and
    #: line tags read by code from a vector PDF's text layer, per page with their rectangles; searchable by tag and boxed on the
    #: page. Local only, sends nothing. The way-back switch. Env: DRAWING_TAGS_ENABLED.
    drawing_tags_enabled: bool = True
    #: Owner, 24 Dec 2026 ("the library keeps growing; it must make the answers better"): each paper's own scope line and the held papers
    #: it names, with their pages, read by code from stored text in idle time (`paper_covers`). They help to choose papers and never hide
    #: one. No model, no request. The way-back switch. Env: PAPER_COVERS_ENABLED.
    paper_covers_enabled: bool = True
    #: P&ID understanding (owner priority 3, 2 Dec 2026; `pid_graph`): a vector drawing page's symbols (shape and tag, the kind a
    #: guess), and the runs of line joining them with their line numbers, read by code and kept per page; a review gives a drawing
    #: page's summary to the reviewer as a labelled reading and names a drawing's pages with no lines "not read for connections".
    #: Local only, sends nothing. The way-back switch. Env: PID_GRAPH_ENABLED.
    pid_graph_enabled: bool = True
    #: A drawing sheet whose text is drawn as lines (no text layer) is read for its lines with the words the LOCAL recogniser reads
    #: from its picture (goal 11 step 2, 16 Dec 2026; `pid_graph_store.recognised_words`, the summary says so). The idle line
    #: reader only, never a review. Local only, sends nothing. The way-back switch. Env: PID_OCR_WORDS_ENABLED.
    pid_ocr_words_enabled: bool = True
    #: A P&ID page read as STRUCTURED ITEMS with where each stands (owner acceptance item 1, 7 Dec 2026; `pid_reading`): equipment,
    #: valves, instruments, line numbers and connections, each with its page and a box, read by code from the text layer and lines
    #: and, through the connected Claude app only (the library picture lane and its send gate, USD 0, never the Claude API), from the
    #: page's picture in overlapping zoomed parts merged by tag; code confirms tags against the text layer and keeps a connection
    #: whose ends are not read items as "unsure". Served read-only to the page API, chat and the review. The way-back switch.
    #: Env: PID_VISION_READING_ENABLED.
    pid_vision_reading_enabled: bool = True
    #: P&ID build list item 4 (8 Dec 2026; `tag_cross.drawing_facts`): code compares a datasheet or specification with the held
    #: drawings that share its equipment tags and gives the FACTS to the focused review's writer and checking engineer with the
    #: listed papers (only drawings on the list shown, past the send gate); the AI decides relevance and revision and writes any
    #: comment, code checks and only flags. Facts the AI did not judge: one disclosed line. The way-back switch.
    #: Env: PID_TAG_CROSS_ENABLED.
    pid_tag_cross_enabled: bool = True
    #: The main search (`/api/search`) also returns the stored readings of pictures that hold its words, labelled with the AI mark
    #: and kept apart from the passages (never ranked among the author's text, never extracted text). Local only. The way-back
    #: switch. Env: PICTURE_READINGS_IN_SEARCH_ENABLED.
    picture_readings_in_search_enabled: bool = True
    #: Which retrieval policy the held-out numbers follow (owner, 2 Dec 2026): "normal" (live use: held-out numbers stay searchable as
    #: historical COMPANY knowledge), "operational" (operational benchmark: only the tested query's own answer is out) or "strict"
    #: (strict benchmark: every held-out number is out of every scope). Anything else reads as "strict". Env: SEARCH_HOLDOUT_POLICY.
    search_holdout_policy: str = "normal"
    #: How a technical query's reply is packed when the connected Claude app writes it (USD 0, no cost ceiling needed): up to this many
    #: of the engineer's kept passages, each up to this many characters, inside this token guard. The Claude API keeps its own
    #: `claude_context_*` ceiling. Measured need (blind CFC benchmark, 1 Dec 2026): 12 to 37 kept sources per query, 5 were sent.
    #: Env: CLAUDE_APP_CONTEXT_PASSAGES / _CHARS / _TOKENS.
    claude_app_context_passages: int = 30
    claude_app_context_chars: int = 4000
    claude_app_context_tokens: int = 60000
    #: Seconds a feature's request (not a review step) waits for the connected Claude app (at most 900, `claude_host.MAX_TIMEOUT`).
    #: Env: CLAUDE_HOST_TASK_TIMEOUT_SECONDS.
    claude_host_task_timeout_seconds: int = 300
    #: Chat in Claude mode may call the database tools (list documents, a paper's latest review, technical-query open items)
    #: whose answers go to Claude: titles, ids, counts and review comments of documents the caller may read; never the
    #: register or a blocked file; never document text (owner, 25 Nov 2026, #1584). Env: CHAT_DATABASE_TOOLS_ENABLED.
    #: OFF by default. Turning it on by default (update 14) was held back by the update 14 review: the review-comment and
    #: records answers did not yet check every referenced paper against the register and block list.
    chat_database_tools_enabled: bool = False
