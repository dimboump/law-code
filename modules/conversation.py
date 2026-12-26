import json
from io import BytesIO
from uuid import uuid4

import numpy as np
import pandas as pd
import streamlit as st

from modules.models import GPT
from modules.mqm import parse_scenario

type Message = dict[str, str]


class ConversationHandler:
    def __init__(self) -> None:
        st.session_state.messages = []

    def add_message(self, message: Message) -> None:
        st.session_state.messages.append(message)

    def get_system_prompt(self) -> str:
        return st.session_state.messages[0]["content"]

    def get_history(self) -> list[Message]:
        return st.session_state.messages

    def clear_prompt_placeholders(self) -> None:
        st.session_state.prompt_placeholders = []

    def export_conversation(self) -> tuple[bytes, str, str]:
        if st.session_state.structured_output:
            print("Exporting Excel file...")
            print(f"{st.session_state.prompt_placeholders=}")
            df = self.get_conversation_table()
            data = self.to_excel(df)  # type: ignore
            file_type = "xlsx"
            mime_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            print("Exporting plain text file...")
            data = "\n\n".join(
                [msg["content"].strip() for msg in st.session_state.messages]
            ).encode("utf-8")
            file_type, mime_type = "txt", "text/plain"

        return data, file_type, mime_type

    def get_conversation_table(self):
        prompt_placeholders: dict[str, str] = st.session_state.get("prompt_placeholders", [])

        if prompt_placeholders is None:
            st.error("Provide prompt placeholders to export the conversation.")

        system_prompt = self.get_system_prompt()
        print(f"Got {system_prompt=}")

        # Same scenario the response schema was built from (see `ViewsManager.scenario`)
        scenario = st.session_state.get("scenario", "S-T")
        parts = parse_scenario(scenario)
        has_source, has_reference, has_target = "S" in parts, "R" in parts, "T" in parts
        print(f"Got {scenario=}")

        for msg in st.session_state.messages:
            if msg["role"] != "assistant":
                continue

            try:
                data = json.loads(msg["content"].strip())
            except json.JSONDecodeError:
                raise ValueError("There is something wrong with the history. Try again later.")

            test_id = uuid4().hex
            rows = []
            print('About to iterate over data["errors"]')
            for err in data["errors"]:
                row = {
                    "test_id": test_id,
                    "test_scenario": scenario,
                    "error_id": uuid4().hex,
                    "source_language": (prompt_placeholders["src_lang"] if has_source else np.nan),
                    "target_language": (prompt_placeholders["tgt_lang"] if has_target else np.nan),
                    "reference_language": (
                        prompt_placeholders["tgt_lang"] if has_reference else np.nan
                    ),
                    "source_text": (prompt_placeholders["source"] if has_source else np.nan),
                    "target_text": (prompt_placeholders["translation"] if has_target else np.nan),
                    "reference_text": (
                        prompt_placeholders["reference"] if has_reference else np.nan
                    ),
                    "error_category": err["category"],
                    "severity": err["severity"],
                    # Keep all span columns in every scenario so exports stay comparable;
                    # spans that do not exist in the scenario come out as NaN.
                    **self.get_span_columns(err, "in_source", "source"),
                    **self.get_span_columns(err, "in_reference", "reference"),
                    **self.get_span_columns(err, "in_target", "target"),
                }
                rows.append(row)
                print(f"{rows=}")
            return pd.DataFrame(rows).reset_index(drop=True)

    @staticmethod
    def get_span_columns(err: dict, key: str, prefix: str) -> dict:
        info = err.get(key)
        if info is None:
            return {
                f"{prefix}_tokens": np.nan,
                f"{prefix}_tokens_index": np.nan,
                f"{prefix}_character_span": np.nan,
            }

        # Exported as lists, like before the LLM returned start/end offsets
        token_start, token_end = info["token_start"], info["token_end"]
        char_start, char_end = info["character_start"], info["character_end"]
        return {
            f"{prefix}_tokens": info["token"],
            f"{prefix}_tokens_index": (
                None
                if token_start is None or token_end is None
                else list(range(token_start, token_end + 1))
            ),
            f"{prefix}_character_span": (
                [] if char_start is None or char_end is None else [char_start, char_end]
            ),
        }

    def to_excel(self, df: pd.DataFrame) -> bytes:
        output = BytesIO()
        writer = pd.ExcelWriter(output, engine="xlsxwriter")
        df.to_excel(writer, index=False)

        worksheet = writer.sheets["Sheet1"]
        worksheet.freeze_panes(1, 0)

        # 2. Text wrap and width for "_text" columns
        text_wrap_format = writer.book.add_format({"text_wrap": True})
        for idx, col in enumerate(df.columns):
            if "_text" in col:
                worksheet.set_column(idx, idx, 69, text_wrap_format)
            else:
                # 4. Autofit for other columns
                max_len = max([len(str(x)) for x in df[col].astype(str)] + [len(col)])
                worksheet.set_column(idx, idx, max_len + 2)

        # 3. Bold important columns
        for col_name in {"test_scenario", "error_category", "severity"}:
            if col_name in df.columns:
                col_idx = df.columns.get_loc(col_name)
                bold_format = writer.book.add_format({"bold": True})
                worksheet.set_column(col_idx, col_idx, None, bold_format)

        writer.close()
        return output.getvalue()

    def calculate_cost(self, n_tokens: int, model: GPT, type: str = "input") -> float:
        if type == "input":
            cost_per_million = model.value.input_tokens_cost
        else:
            cost_per_million = model.value.output_tokens_cost
        return n_tokens * (cost_per_million / 1_000_000)
