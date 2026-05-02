import time
import streamlit as st

from core.search import search_company, format_snippets
from core.generate import generate_jd, MODEL_NAME, TONE_OPTIONS
from core.moderate import detect_banned, detect_missing_sections, llm_review
from core.usage import today_count, DAILY_LIMIT
from core import history

st.set_page_config(page_title="JD 자동생성기", page_icon="📝", layout="wide")

st.title("📝 JD 자동생성기")
st.caption(f"ACME 내부 도구 · V1.4 · {MODEL_NAME} + 톤 자동 추정 + 히스토리 + SSRF 가드")

# ── 사이드바 ─────────────────────────────────────────────────
with st.sidebar:
    st.markdown("### 📊 성과 지표 (PRD §8)")
    m = history.metrics()
    if m["count"] == 0:
        st.caption("아직 데이터 없음 — JD 생성 후 표시됩니다.")
    else:
        col_a, col_b = st.columns(2)
        with col_a:
            st.metric("누적", f"{m['count']}건")
            st.metric(
                "평균 시간",
                f"{m['avg_elapsed']:.1f}초",
                delta=f"목표 {history.TARGET_ELAPSED_SEC}초 이하",
                delta_color="off",
            )
        with col_b:
            st.metric(
                "결합 성공률",
                f"{m['combined_success_rate']:.0f}%",
                delta="목표 70%",
                delta_color="off",
                help="5분 이내 + 수정 30% 이하인 건의 비율",
            )
            st.metric(
                "평균 수정량",
                f"{m['avg_mod_ratio']:.1f}%" if m["edited_count"] > 0 else "-",
                delta=f"편집 {m['edited_count']}건",
                delta_color="off",
                help="편집 저장된 건 기준",
            )

    st.markdown("---")
    st.markdown("### 💰 비용 안전장치")
    st.markdown(f"- **모델**: `{MODEL_NAME}` (무료 티어)")
    st.markdown(f"- **오늘 사용**: {today_count()} / {DAILY_LIMIT} 건")
    st.progress(min(today_count() / DAILY_LIMIT, 1.0))
    st.markdown("---")
    st.markdown("### 🔍 데이터 소스")
    st.markdown("- 네이버 검색 API")
    st.markdown("- 회사 홈페이지 자동 fetch")
    st.markdown(f"- Google Gemini ({MODEL_NAME})")

YEARS_OPTIONS = [
    "무관",
    "신입",
    "주니어 (1~3년)",
    "미들 (3~5년)",
    "시니어 (5~10년)",
    "스태프/리드 (10년 이상)",
]

TONE_LABELS = list(TONE_OPTIONS.keys())


def _format_tone(key: str) -> str:
    return TONE_OPTIONS.get(key, key)


# ── 탭 ───────────────────────────────────────────────────────
tab_create, tab_history = st.tabs(["✏️ 새로 만들기", "📚 히스토리"])

# ============================================================
# 탭 1: 새로 만들기
# ============================================================
with tab_create:
    with st.form("jd_form"):
        st.caption(
            "⚠️ 입력 정보는 외부 LLM(Google Gemini)으로 전송됩니다. "
            "비공개·미발표 정보(미공개 임금·인사 결정·NDA 대상 정보 등)는 입력하지 마세요."
        )
        col1, col2 = st.columns(2)
        with col1:
            company = st.text_input("기업명", placeholder="예: 쿠팡")
        with col2:
            position = st.text_input("포지션명", placeholder="예: 백엔드 개발자")
        col3, col4 = st.columns(2)
        with col3:
            years = st.selectbox("희망 연차", YEARS_OPTIONS, index=0)
        with col4:
            tone = st.selectbox("톤", TONE_LABELS, index=0, format_func=_format_tone)

        with st.expander("📋 공고 세부사항 (선택 — 입력하면 AI 추정 대신 그대로 사용)", expanded=False):
            st.caption("매번 달라지는 정보는 여기 입력하세요. 빈 칸은 [확인 필요]로 표시됩니다.")
            d_col1, d_col2 = st.columns(2)
            with d_col1:
                pd_location = st.text_input("근무지", placeholder="예: 서울 강남구 본사 (재택 병행)")
                pd_employment = st.text_input("근무 형태", placeholder="예: 정규직 (수습 3개월)")
                pd_hours = st.text_input("근무 시간", placeholder="예: 평일 09-18, 유연근무제")
            with d_col2:
                pd_compensation = st.text_area(
                    "처우 / 연봉",
                    placeholder="예: 5,500~8,000만원 (경력에 따라 협의)",
                    height=68,
                )
                pd_benefits = st.text_area(
                    "복지",
                    placeholder="예: 4대보험, 연차 25일, 점심 식대, 도서·교육비, 건강검진",
                    height=68,
                )
            pd_process = st.text_area(
                "전형 절차",
                placeholder="예: 서류 → 1차 직무 인터뷰 → 2차 컬처핏 인터뷰 → 처우 협의",
                height=68,
            )
            pd_other = st.text_area(
                "기타 (강조하고 싶은 내용)",
                placeholder="예: 우수 인재 사이닝 보너스 / 본인 이름 명함 / 사내 카페...",
                height=68,
            )

        use_llm_review = st.checkbox(
            "🤖 LLM 의미 검수 사용 (호출 1건 추가 소비)",
            value=False,
            help="키워드 룰로 못 잡는 미묘한 차별 표현·뉘앙스를 LLM이 추가 점검합니다.",
        )
        submitted = st.form_submit_button("JD 생성", type="primary", use_container_width=True)

    if submitted:
        if not company.strip() or not position.strip():
            st.error("기업명과 포지션명을 모두 입력하세요.")
            st.stop()

        started = time.time()

        with st.spinner("🔍 네이버 검색 + 회사 홈페이지 보강 중..."):
            try:
                search_result = search_company(company.strip())
                snippets_text = format_snippets(search_result)
            except Exception as e:
                st.error(f"검색 실패: {e}")
                st.stop()

        posting_details = {
            "location": pd_location,
            "employment_type": pd_employment,
            "work_hours": pd_hours,
            "compensation": pd_compensation,
            "benefits": pd_benefits,
            "process": pd_process,
            "other": pd_other,
        }

        with st.spinner("✍️ Gemini가 JD 작성 중..."):
            try:
                gen = generate_jd(
                    company.strip(),
                    position.strip(),
                    snippets_text,
                    years,
                    tone,
                    posting_details=posting_details,
                )
            except Exception as e:
                st.error(f"생성 실패: {e}")
                st.stop()

        jd_text = gen["jd"]
        findings = detect_banned(jd_text)
        missing = detect_missing_sections(jd_text)
        llm_findings = []
        if use_llm_review:
            with st.spinner("🤖 LLM 의미 검수 중..."):
                llm_findings = llm_review(jd_text)
        elapsed = time.time() - started

        entry_id = history.add(
            company=company.strip(),
            position=position.strip(),
            years=years,
            jd=jd_text,
            elapsed=elapsed,
            moderation_count=len(findings),
            tone_requested=tone,
            tone_id=gen.get("tone_id"),
            tone_reason=gen.get("tone_reason"),
            posting_details={k: v for k, v in posting_details.items() if v and v.strip()},
        )

        # 텍스트 영역 위젯 상태 초기화 — key가 있는 위젯은 value 파라미터를 무시하므로,
        # 새 생성 시 이전 회사 내용이 유지되는 버그 방지를 위해 명시적으로 제거
        st.session_state.pop("edited_text", None)

        st.session_state["jd_text"] = jd_text
        st.session_state["search_result"] = search_result
        st.session_state["elapsed"] = elapsed
        st.session_state["findings"] = findings
        st.session_state["missing"] = missing
        st.session_state["llm_findings"] = llm_findings
        st.session_state["entry_id"] = entry_id
        st.session_state["tone_meta"] = {
            "requested": tone,
            "tone_id": gen.get("tone_id"),
            "tone_reason": gen.get("tone_reason"),
        }

    if "jd_text" in st.session_state:
        jd_text = st.session_state["jd_text"]
        elapsed = st.session_state.get("elapsed", 0)
        findings = st.session_state.get("findings", [])
        entry_id = st.session_state.get("entry_id")
        tone_meta = st.session_state.get("tone_meta", {})

        st.success(f"✅ 생성 완료 ({elapsed:.1f}초) · 히스토리 ID: `{entry_id}`")

        if tone_meta:
            requested = tone_meta.get("requested", "auto")
            applied = tone_meta.get("tone_id")
            reason = tone_meta.get("tone_reason")
            if requested == "auto" and applied:
                st.info(f"🤖 자동 추정 톤: **{TONE_OPTIONS.get(applied, applied)}**" + (f" — {reason}" if reason else ""))
            elif requested != "auto":
                st.info(f"🎨 지정 톤: **{TONE_OPTIONS.get(requested, requested)}**")

        missing = st.session_state.get("missing", [])
        llm_findings = st.session_state.get("llm_findings", [])

        # 🔴 빨강: 키워드 룰 (차단 권고)
        if findings:
            st.error(f"🔴 [차단 권고] 차별 키워드 검출 {len(findings)}건 — 게시 전 즉시 수정 필수")
            with st.expander("키워드 검출 상세", expanded=True):
                for f in findings:
                    st.markdown(
                        f"- **{f['category']}** · 매칭: `{f['matched']}` · 근거 법령: {f['law']}"
                    )

        # 🟡 노랑: LLM 의미 검수 (경고)
        if llm_findings:
            st.warning(f"🟡 [통독 검토] LLM 의미 검수 {len(llm_findings)}건 — 미묘한 차별 표현 가능성")
            with st.expander("LLM 검수 상세", expanded=True):
                for f in llm_findings:
                    snippet = f.get("snippet", "")
                    st.markdown(
                        f"- **{f.get('category', '')}** "
                        + (f"· 매칭: `{snippet}` " if snippet else "")
                        + f"· {f.get('reason', '')}"
                    )

        # 🔵 파랑: 필수 항목 누락 (권고)
        if missing:
            st.info(f"🔵 [권고 보완] 필수/권고 항목 누락 {len(missing)}건 — 고객사에 추가 정보 요청 권장")
            with st.expander("누락 상세", expanded=False):
                for f in missing:
                    st.markdown(f"- **{f['section']}** — {f['reason']}")

        if not findings and not llm_findings and not missing:
            st.success("✅ [검수 통과] 차별 키워드·LLM 의미·필수 항목 모두 이상 없음")

        st.subheader("생성된 JD (편집 가능)")
        # edited_text가 비어있으면 jd_text로 초기화 (생성/재생성 직후 진입)
        if "edited_text" not in st.session_state:
            st.session_state["edited_text"] = jd_text
        edited = st.text_area(
            "결과",
            height=600,
            label_visibility="collapsed",
            key="edited_text",
        )

        col_a, col_b, col_c, col_d = st.columns([1, 1, 1, 3])
        with col_a:
            if st.button("💾 편집 저장", use_container_width=True, help="현재 편집 내용을 히스토리에 반영"):
                if entry_id and history.update_jd(entry_id, edited):
                    st.toast("✅ 편집 내용 히스토리에 저장됨", icon="💾")
                    st.session_state["jd_text"] = edited
                    st.session_state["edited_text"] = edited
        with col_b:
            st.download_button(
                "📄 .md",
                data=edited,
                file_name=f"JD_{entry_id}.md" if entry_id else "JD.md",
                mime="text/markdown",
                use_container_width=True,
            )
        with col_c:
            current_edit = st.session_state.get("edited_text", "")
            has_edits = current_edit and current_edit.strip() != jd_text.strip()
            if st.button(
                "🔄 다시 생성",
                use_container_width=True,
                help="현재 편집 내용이 유지된 상태면 확인 단계가 추가됩니다.",
            ):
                if has_edits and not st.session_state.get("confirm_regen"):
                    st.session_state["confirm_regen"] = True
                else:
                    for k in ("jd_text", "search_result", "elapsed", "findings", "missing", "llm_findings", "entry_id", "tone_meta", "edited_text", "confirm_regen"):
                        st.session_state.pop(k, None)
                    st.rerun()

            if st.session_state.get("confirm_regen"):
                st.warning("⚠️ 편집한 내용이 모두 사라집니다. 정말 다시 생성?")
                col_yes, col_no = st.columns(2)
                with col_yes:
                    if st.button("✅ 폐기하고 재생성", type="primary", use_container_width=True):
                        for k in ("jd_text", "search_result", "elapsed", "findings", "missing", "llm_findings", "entry_id", "tone_meta", "edited_text", "confirm_regen"):
                            st.session_state.pop(k, None)
                        st.rerun()
                with col_no:
                    if st.button("❌ 취소", use_container_width=True):
                        st.session_state.pop("confirm_regen", None)
                        st.rerun()

        st.code(edited, language="markdown")
        st.caption("위 코드 블록 우상단의 복사 버튼으로 클립보드에 복사할 수 있습니다.")

        with st.expander("🔍 참고: 사용된 검색 스니펫"):
            sr = st.session_state.get("search_result", {})
            if sr.get("homepage_url"):
                st.markdown(f"**🏠 자동 탐지된 공식 홈페이지**: [{sr['homepage_url']}]({sr['homepage_url']})")
                if sr.get("homepage_text"):
                    st.caption(f"본문 {len(sr['homepage_text'])}자 추출됨")
                else:
                    st.caption("⚠️ 본문 추출 실패 (접근 차단 또는 파싱 불가)")
            else:
                st.caption("ℹ️ 공식 홈페이지 자동 탐지 실패")
            for category in ("web", "news"):
                items = sr.get(category, [])
                if items:
                    st.markdown(f"**{category.upper()}**")
                    for it in items:
                        st.markdown(f"- [{it['title']}]({it['link']})  \n  {it['snippet']}")

# ============================================================
# 탭 2: 히스토리
# ============================================================
with tab_history:
    st.subheader("📚 생성 히스토리")

    col_search, col_clear = st.columns([4, 1])
    with col_search:
        query = st.text_input(
            "회사명·포지션명으로 검색",
            placeholder="예: 쿠팡 / 백엔드",
            label_visibility="collapsed",
        )
    with col_clear:
        if st.button("🗑️ 전체 삭제", use_container_width=True, type="secondary"):
            st.session_state["confirm_clear"] = True

        if st.session_state.get("confirm_clear"):
            if st.button("⚠️ 정말 전체 삭제", type="primary", use_container_width=True):
                count = history.clear_all()
                st.session_state.pop("confirm_clear", None)
                st.toast(f"✅ {count}건 삭제 완료", icon="🗑️")
                st.rerun()

    entries = history.list_all(query)

    if not entries:
        st.info("아직 저장된 JD가 없습니다." if not query else f"'{query}' 검색 결과 없음.")
    else:
        st.caption(f"{len(entries)}건 표시 (최신순)")

        for entry in entries:
            label_top = f"**{entry['company']}** · {entry['position']} · {entry['years']}"
            mod_str = f"수정 {entry.get('mod_ratio', 0):.1f}%" if entry.get("mod_ratio", 0) > 0 else "수정 없음"
            tone_id = entry.get("tone_id") or entry.get("tone_requested", "")
            tone_str = TONE_OPTIONS.get(tone_id, tone_id) if tone_id else ""
            label_meta_parts = [
                f"`{entry['id']}`",
                entry["created_at"][:16].replace("T", " "),
                f"{entry['elapsed']}초",
                mod_str,
                f"검출 {entry['moderation_count']}건",
            ]
            if tone_str:
                label_meta_parts.insert(2, f"톤 {tone_str}")
            label_meta = " · ".join(label_meta_parts)

            with st.expander(f"{label_top}  \n{label_meta}", expanded=False):
                if entry.get("tone_reason"):
                    st.caption(f"🤖 추정 근거: {entry['tone_reason']}")
                st.code(entry["jd"], language="markdown")

                col1, col2, col3 = st.columns([1, 1, 4])
                with col1:
                    st.download_button(
                        "📄 .md",
                        data=entry["jd"],
                        file_name=f"JD_{entry['id']}.md",
                        mime="text/markdown",
                        key=f"dl_{entry['id']}",
                        use_container_width=True,
                    )
                with col2:
                    if st.button("🗑️ 삭제", key=f"del_{entry['id']}", use_container_width=True):
                        history.delete(entry["id"])
                        st.toast(f"✅ 삭제됨", icon="🗑️")
                        st.rerun()
