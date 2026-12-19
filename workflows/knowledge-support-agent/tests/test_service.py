from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_workflow_hub.knowledge_support_agent.contracts import (
    AgentConfig,
    CodeGraphConfig,
    EmbeddingConfig,
    KnowledgeSource,
    SupplementalSkill,
    WikiConfig,
)
from agent_workflow_hub.knowledge_support_agent.embeddings import EmbeddingUnavailable
from agent_workflow_hub.knowledge_support_agent.service import (
    GitTreeEntry,
    KnowledgeSupportService,
)
from agent_workflow_hub.knowledge_support_agent.store import (
    InMemoryTableBackend,
    KnowledgeStore,
)


class FakeGitReader:
    def __init__(self) -> None:
        self.sha = "a" * 40
        self.entries = (
            GitTreeEntry(mode="100644", object_type="blob", object_id="1" * 40, path="README.md"),
            GitTreeEntry(mode="100644", object_type="blob", object_id="2" * 40, path="src/login.py"),
            GitTreeEntry(mode="100644", object_type="blob", object_id="3" * 40, path=".env"),
        )
        self.blobs = {
            "README.md": b"# Login\n\nLogin failures are documented here.",
            "src/login.py": b"def authenticate(user):\n    pass\n",
            ".env": b"PASSWORD=secret",
        }
        self.show_calls: list[tuple[str, str]] = []
        self.fail = False

    def head_sha(self, repository: Path) -> str:
        if self.fail:
            raise RuntimeError("git unavailable")
        return self.sha

    def list_tree(self, repository: Path, sha: str):
        if self.fail:
            raise RuntimeError("git unavailable")
        return self.entries

    def show_file(self, repository: Path, sha: str, path: str) -> bytes:
        if self.fail:
            raise RuntimeError("git unavailable")
        self.show_calls.append((sha, path))
        return self.blobs[path]


class FakeEmbedder:
    def __init__(self, *, unavailable: bool = False) -> None:
        self.unavailable = unavailable
        self.calls: list[tuple[str, ...]] = []

    def embed(self, texts):
        if self.unavailable:
            raise EmbeddingUnavailable("ollama unavailable")
        self.calls.append(tuple(texts))
        return tuple((1.0, float(index + 1)) for index, _ in enumerate(texts))


class FailingStateBackend(InMemoryTableBackend):
    def __init__(self) -> None:
        super().__init__()
        self.fail_source_state = False

    def replace(self, name, rows) -> None:
        if name == "source_state" and self.fail_source_state:
            raise RuntimeError("source state write failed")
        super().replace(name, rows)


def config(
    tmp_path: Path,
    *,
    collected=False,
    wiki=False,
    code_graph_mode="off",
) -> AgentConfig:
    source = (
        KnowledgeSource(
            source_id="wiki",
            source_type="collected-document",
            path=(tmp_path / "missing-wiki.txt").resolve(),
            origin_url="https://example.invalid/wiki",
        )
        if collected
        else KnowledgeSource(
            source_id="repo",
            source_type="git",
            repository=(tmp_path / "repo").resolve(),
            include_code=True,
        )
    )
    return AgentConfig(
        schema_version="1.0",
        agent_id="support",
        display_name="Support",
        purpose="Answer questions",
        audiences=("internal",),
        workdir=(tmp_path / "runtime").resolve(),
        sources=(source,),
        supplemental_skills=(
            SupplementalSkill(name="jenkins-operations", purpose="查询流水线"),
        ),
        embedding=EmbeddingConfig(
            provider="ollama",
            base_url="http://127.0.0.1:11434",
            model="qwen3-embedding:0.6b",
            fallback="fts",
        ),
        wiki=(
            WikiConfig(
                provider="karpathy-llm-wiki",
                source_id="compiled-wiki",
                workspace=(tmp_path / "wiki-workspace").resolve(),
            )
            if wiki
            else None
        ),
        code_graph=CodeGraphConfig(
            provider="codegraphcontext",
            mode=code_graph_mode,
        ),
    )


def service(
    tmp_path: Path,
    reader: FakeGitReader,
    *,
    unavailable=False,
    collected=False,
    wiki=False,
    code_graph_mode="off",
    backend=None,
):
    cfg = config(
        tmp_path,
        collected=collected,
        wiki=wiki,
        code_graph_mode=code_graph_mode,
    )
    target = KnowledgeStore(
        (cfg.workdir / "knowledge-support" / "lancedb").resolve(),
        backend=backend or InMemoryTableBackend(),
    )
    return KnowledgeSupportService(
        cfg,
        store=target,
        embedder=FakeEmbedder(unavailable=unavailable),
        git_reader=reader,
    ), target


def test_git_build_reads_only_exact_commit_blobs_and_skips_secrets(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader)

    result = subject.build()

    assert result.status == "built"
    assert reader.show_calls == [
        ("a" * 40, "README.md"),
        ("a" * 40, "src/login.py"),
    ]
    assert all(row["source_path"] != ".env" for row in target.knowledge_rows())
    assert result.source_versions == {"repo": "a" * 40}


def test_unchanged_build_does_not_read_blobs_again(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, _ = service(tmp_path, reader)
    assert subject.build().status == "built"
    calls = list(reader.show_calls)

    result = subject.refresh()

    assert result.status == "unchanged"
    assert reader.show_calls == calls


def test_new_head_only_reads_changed_blob(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, _ = service(tmp_path, reader)
    subject.build()
    reader.show_calls.clear()
    reader.sha = "b" * 40
    reader.entries = (
        replace(reader.entries[0]),
        GitTreeEntry(mode="100644", object_type="blob", object_id="4" * 40, path="src/login.py"),
    )
    reader.blobs["src/login.py"] = b'def authenticate(user):\n    """Check login."""\n'

    result = subject.refresh()

    assert result.status == "built"
    assert reader.show_calls == [("b" * 40, "src/login.py")]


def test_incremental_reuse_never_copies_same_path_from_another_source(
    tmp_path: Path,
) -> None:
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader)
    assert subject.build().status == "built"
    repo_readme = next(
        dict(row)
        for row in target.knowledge_rows()
        if row["source_path"] == "README.md"
    )
    other_readme = {
        **repo_readme,
        "chunk_id": "other-source-readme",
        "source_id": "repo-two",
        "content": "Repository two login notes.",
    }
    second_source = replace(
        config(tmp_path).sources[0],
        source_id="repo-two",
        include_code=False,
    )

    chunks, _, _, _ = subject._build_git_source(
        second_source,
        {"version": "b" * 40, "entries": reader.entries},
        {
            "manifest_json": '{"README.md": "1111111111111111111111111111111111111111"}'
        },
        [repo_readme, other_readme],
    )

    assert len(chunks) == 1
    assert chunks[0].source_id == "repo-two"
    assert chunks[0].content == "Repository two login notes."


def test_query_refresh_failure_uses_old_index_and_marks_stale(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader)
    subject.build()
    old_rows = target.knowledge_rows()
    reader.fail = True

    result = subject.query("Login failures")

    assert result["stale"] is True
    assert result["evidence"]
    assert target.knowledge_rows() == old_rows


def test_state_publish_failure_keeps_previous_generation_active(tmp_path: Path) -> None:
    reader = FakeGitReader()
    backend = FailingStateBackend()
    subject, target = service(tmp_path, reader, backend=backend)
    assert subject.build().status == "built"
    old_rows = target.knowledge_rows()

    reader.sha = "b" * 40
    reader.entries = (
        replace(reader.entries[0]),
        GitTreeEntry(
            mode="100644",
            object_type="blob",
            object_id="4" * 40,
            path="src/login.py",
        ),
    )
    reader.blobs["src/login.py"] = b"def authenticate_v2(user):\n    pass\n"
    backend.fail_source_state = True

    result = subject.refresh()

    assert result.status == "failed"
    assert result.source_versions == {"repo": "a" * 40}
    assert target.knowledge_rows() == old_rows


def test_first_publish_failure_exposes_no_unactivated_generation(
    tmp_path: Path,
) -> None:
    reader = FakeGitReader()
    backend = FailingStateBackend()
    backend.fail_source_state = True
    subject, target = service(tmp_path, reader, backend=backend)

    result = subject.build()

    assert result.status == "failed"
    assert target.source_state() == ()
    assert target.knowledge_rows() == ()


def test_embedding_failure_returns_fts_and_supplemental_suggestion(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, _ = service(tmp_path, reader, unavailable=True)
    assert subject.build().degraded is True

    result = subject.query("authenticate")

    assert result["mode"] == "fts_degraded"
    assert result["evidence"]
    assert result["supplemental_skills"] == ["jenkins-operations"]
    assert result["summary_requests"][0]["symbol"] == "authenticate"


def test_missing_collected_material_requests_information_collection(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader, collected=True)

    result = subject.build()

    assert result.status == "needs_materialization"
    assert result.materialization_sources == ("wiki",)
    assert target.knowledge_rows() == ()


def test_enrichment_is_inferred_and_bound_to_commit(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader)
    subject.build()

    result = subject.refresh(
        enrichment=(
            {
                "source_id": "repo",
                "path": "src/login.py",
                "symbol": "authenticate",
                "summary": "验证用户登录信息。",
                "commit_sha": "a" * 40,
            },
        )
    )

    assert result.status == "built"
    enriched = next(
        row for row in target.knowledge_rows()
        if row["source_kind"] == "generated-code-summary"
    )
    assert enriched["inferred"] is True
    assert enriched["source_version"] == "a" * 40


def test_degraded_build_retries_vectors_when_source_is_unchanged(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader, unavailable=True)
    assert subject.build().degraded is True
    subject._embedder.unavailable = False

    result = subject.refresh()

    assert result.status == "built"
    assert result.degraded is False
    assert all(row["vector_json"] for row in target.knowledge_rows())


def test_wiki_pages_are_indexed_as_derived_navigation_not_raw_evidence(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "wiki-workspace"
    raw = workspace / "raw" / "product"
    wiki = workspace / "wiki" / "product"
    raw.mkdir(parents=True)
    wiki.mkdir(parents=True)
    (raw / "source.md").write_text("The service retries twice.", encoding="utf-8")
    (wiki / "retries.md").write_text(
        "# Retry policy\n\n"
        "**Raw:** [Source](../../raw/product/source.md)\n\n"
        "## Behavior\n\nThe service retries twice.\n",
        encoding="utf-8",
    )
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader, wiki=True)

    build = subject.build()
    result = subject.query("retries twice")

    assert build.status == "built"
    assert build.wiki_status == "ready"
    wiki_rows = [
        row for row in target.knowledge_rows()
        if row["source_kind"] == "llm-wiki"
    ]
    assert wiki_rows
    assert all(row["knowledge_kind"] == "wiki" for row in wiki_rows)
    assert all(row["inferred"] is True for row in wiki_rows)
    assert all(row["generated_by"] == "karpathy-llm-wiki" for row in wiki_rows)
    assert result["wiki_verification_candidates"][0]["source_refs"] == [
        "raw/product/source.md"
    ]


def test_missing_wiki_output_does_not_block_authoritative_rag_build(
    tmp_path: Path,
) -> None:
    reader = FakeGitReader()
    subject, target = service(tmp_path, reader, wiki=True)

    result = subject.build()

    assert result.status == "built"
    assert result.wiki_status == "needs_ingest"
    assert result.source_versions == {"repo": "a" * 40}
    assert all(row["knowledge_kind"] != "wiki" for row in target.knowledge_rows())


def test_wiki_refresh_embeds_only_changed_pages(tmp_path: Path) -> None:
    workspace = tmp_path / "wiki-workspace" / "wiki"
    workspace.mkdir(parents=True)
    first = workspace / "first.md"
    second = workspace / "second.md"
    first.write_text("# First\n\nFirst page.\n", encoding="utf-8")
    second.write_text("# Second\n\nSecond page.\n", encoding="utf-8")
    reader = FakeGitReader()
    subject, _ = service(tmp_path, reader, wiki=True)
    embedder = subject._embedder

    assert subject.build().status == "built"
    embedder.calls.clear()
    second.write_text("# Second\n\nSecond page changed.\n", encoding="utf-8")

    result = subject.refresh()

    assert result.status == "built"
    assert embedder.calls == [("Second page changed.",)]


def test_code_graph_auto_requests_only_structural_code_queries(
    tmp_path: Path,
) -> None:
    reader = FakeGitReader()
    subject, _ = service(tmp_path, reader, code_graph_mode="auto")

    structural = subject.query("谁调用 authenticate，影响范围是什么？")
    ordinary = subject.query("authenticate 的用途是什么？")

    assert structural["code_graph_request"]["status"] == "candidate"
    assert structural["code_graph_request"]["provider"] == "codegraphcontext"
    assert structural["code_graph_request"]["condition"] == (
        "call_only_if_rag_evidence_cannot_establish_relationship"
    )
    assert ordinary["code_graph_request"] == {
        "status": "not_requested",
        "provider": "codegraphcontext",
        "reason": "no_structural_code_intent",
        "fallback": "rag",
    }


def test_code_graph_is_disabled_by_default(tmp_path: Path) -> None:
    reader = FakeGitReader()
    subject, _ = service(tmp_path, reader)

    result = subject.query("调用链")

    assert result["code_graph_request"] == {
        "status": "disabled",
        "provider": "codegraphcontext",
        "fallback": "rag",
    }


def test_code_graph_on_requests_even_without_structural_intent(
    tmp_path: Path,
) -> None:
    reader = FakeGitReader()
    subject, _ = service(tmp_path, reader, code_graph_mode="on")

    result = subject.query("authenticate 的用途是什么？")

    assert result["code_graph_request"]["status"] == "requested"
    assert result["code_graph_request"]["reason"] == "forced"
    assert result["code_graph_request"]["repositories"] == [
        str((tmp_path / "repo").resolve())
    ]

def test_refresh_publishes_only_changed_sources_and_hides_retired_rows(tmp_path):
    from dataclasses import replace

    class Trace(InMemoryTableBackend):
        def __init__(self):
            super().__init__()
            self.writes = []
            self.fail = False

        def append(self, name, rows):
            self.writes.extend(row["source_id"] for row in rows)
            super().append(name, rows)

        def retire(self, active):
            if self.fail:
                raise RuntimeError("injected maintenance failure")
            super().retire(active)

    backend = Trace()
    subject, store = service(tmp_path, FakeGitReader(), backend=backend)
    docs = []
    for name in ("first", "second"):
        path = tmp_path / (name + ".txt")
        path.write_text(name, encoding="utf-8")
        docs.append(KnowledgeSource(source_id=name, source_type="local-file", path=path))
    subject._config = replace(subject._config, sources=tuple(docs))
    assert subject.build().status == "built"
    original = store.source_state()
    backend.writes.clear()
    backend.fail = True
    docs[0].path.write_text("first changed", encoding="utf-8")
    assert subject.refresh().status == "built"
    assert set(backend.writes) == {"first"}
    assert store.source_state()[1] == original[1]
    assert {row["content"] for row in store.knowledge_rows()} == {"first changed", "second"}
    assert subject.refresh().status == "unchanged"
    backend.fail = False
    subject._config = replace(subject._config, sources=(docs[1],))
    assert subject.refresh().status == "built"
    assert [r["source_id"] for r in backend.read("knowledge")] == ["second"]


def test_missing_previously_indexed_wiki_preserves_snapshot(tmp_path):
    directory = tmp_path / "wiki-workspace" / "wiki"
    directory.mkdir(parents=True)
    page = directory / "test.md"
    page.write_text("# Test\\n\\nKnown facts", encoding="utf-8")
    subject, store = service(tmp_path, FakeGitReader(), wiki=True)
    assert subject.build().status == "built"
    prior = store.source_state()
    page.unlink()
    result = subject.refresh()
    assert result.status == "failed"
    assert result.wiki_status == "needs_ingest"
    assert store.source_state() == prior
