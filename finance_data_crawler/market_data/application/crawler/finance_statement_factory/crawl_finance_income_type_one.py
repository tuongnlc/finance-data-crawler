from finance_data_crawler.shared.application.crawler.base import BasePlaywrightCrawler
from typing import Any, Callable, ClassVar, TypeVar
from bs4 import BeautifulSoup
from typing import Any, AsyncIterator


TProduct = TypeVar("TProduct", bound=BasePlaywrightCrawler)

class CrawlIncomeStatementTypeOne(BasePlaywrightCrawler):
    def __init__(self, headless: bool = True) -> None:
        super().__init__(headless=headless)

    async def scroll_page(self):
        # FireAnt renders the statement as a collapsible tree and hides rows
        # without data. Turn on "Hiện dòng trống" (show empty rows) FIRST so that
        # every indicator is present in the DOM, then expand all collapsed
        # sections (clicking the first collapsed node also reveals nested ones).
        show_empty_rows = self.page.get_by_role("switch", name="Hiện dòng trống").first
        try:
            await show_empty_rows.wait_for(state="visible", timeout=3000)
            if await show_empty_rows.get_attribute("aria-checked") != "true":
                await show_empty_rows.click()
                await self.page.wait_for_timeout(1000)
        except Exception:
            pass

        collapsed = self.page.locator(
            'table.border-separate tbody td:first-child button[aria-expanded="false"]'
        )
        for _ in range(100):
            if await collapsed.count() == 0:
                break
            try:
                await collapsed.first.click(timeout=1500)
            except Exception:
                break
            await self.page.wait_for_timeout(100)

        await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
        await self.page.wait_for_timeout(500)

    def _parse_string_to_int(self, value: Any) -> Any:
        if value is None:
            return 0

        if isinstance(value, (int, float)):
            return value

        if isinstance(value, str):
            cleaned = value.strip()
            # FireAnt uses typographic dashes for empty/negative cells: the
            # unicode minus sign "−" (U+2212) plus en/em dashes. Normalise them
            # to the ASCII hyphen so int()/float() can parse negative numbers.
            cleaned = cleaned.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
            if cleaned in ("", "-"):
                return 0

            # FireAnt renders numbers in Vietnamese locale: "." as the thousands
            # separator and "," as the decimal separator (e.g. "83.994.558").
            cleaned = cleaned.replace(".", "").replace(",", ".")
            try:
                return int(float(cleaned))
            except ValueError:
                return value
        else:
            raise ValueError(f"Expected str or int, got {type(value)}")

    async def _close_popup(self) -> None:
        close_button = self.page.get_by_role("button", name="Close").first
        try:
            await close_button.wait_for(state="visible", timeout=3000)
            await close_button.click()
        except Exception:
            pass

    async def _open_financial_statement(self) -> None:
        tai_chinh_tab = self.page.get_by_role("tab", name="Tài chính").first
        await tai_chinh_tab.wait_for(state="visible", timeout=5000)
        await tai_chinh_tab.click()
        await self.page.wait_for_timeout(1000)

        bao_cao_tai_chinh_tab = self.page.get_by_role("tab", name="Báo cáo tài chính").first
        await bao_cao_tai_chinh_tab.wait_for(state="visible", timeout=5000)
        await bao_cao_tai_chinh_tab.click()
        await self.page.wait_for_timeout(1000)

        # The new UI defaults to yearly data; switch to quarters.
        quy_tab = self.page.get_by_role("tab", name="Quý", exact=True).first
        await quy_tab.wait_for(state="visible", timeout=5000)
        await quy_tab.click()
        await self.page.wait_for_timeout(1000)

        bao_cao_ket_qua_kinh_doanh_tag = self.page.get_by_role(
            "tab", name="Kết quả kinh doanh", exact=True
        ).first
        await bao_cao_ket_qua_kinh_doanh_tag.wait_for(state="visible", timeout=5000)
        await bao_cao_ket_qua_kinh_doanh_tag.click()
        await self.page.wait_for_timeout(1000)

        # The new UI defaults to billions ("Tỷ"); the stored unit is millions
        # ("Triệu"), so switch to keep the same scale as before.
        trieu_tab = self.page.get_by_role("tab", name="Triệu", exact=True).first
        await trieu_tab.wait_for(state="visible", timeout=5000)
        await trieu_tab.click()
        await self.page.wait_for_timeout(1000)

    def _map_keys(self, items: list[dict[str, Any]]) -> None:
        mapping_keyword = {
            "stock_id": "stock_id",
            "year": "year",
            "quarter": "quarter",
            "1. Tổng doanh thu hoạt động kinh doanh": "gross_revenue",
            "2. Các khoản giảm trừ doanh thu": "revenue_deductions",
            "3. Doanh thu thuần": "net_revenue",
            "4. Giá vốn hàng bán": "cost_of_goods_sold",
            "5. Lợi nhuận gộp": "gross_profit",
            "6. Doanh thu hoạt động tài chính": "financial_income",
            "7. Chi phí tài chính": "financial_expenses",
            "Trong đó: Chi phí lãi vay": "interest_expense",
            "8. Phần lợi nhuận hoặc lỗ trong công ty liên kết liên doanh": "jv_associates_profit",
            "9. Chi phí bán hàng": "selling_expenses",
            "10. Chi phí quản lý doanh nghiệp": "general_and_administrative_expenses",
            "11. Lợi nhuận thuần từ hoạt động kinh doanh": "net_operating_profit",
            "12. Thu nhập khác": "other_income",
            "13. Chi phí khác": "other_expenses",
            "14. Lợi nhuận khác": "other_profit",
            "15. Tổng lợi nhuận kế toán trước thuế": "total_accounting_profit_before_tax",
            "16. Chi phí thuế TNDN hiện hành": "current_corporate_income_tax_expense",
            "17. Chi phí thuế TNDN hoãn lại": "deferred_corporate_income_tax_expense",
            "18. Chi phí thuế TNDN": "corporate_income_tax_expense",
            "19. Lợi nhuận sau thuế thu nhập doanh nghiệp": "net_profit_after_corporate_income_tax",
            "20. Lợi nhuận sau thuế của cổ đông không kiểm soát": "non_controlling_interests",
            "21. Lợi nhuận sau thuế của cổ đông của công ty mẹ": "net_profit_parent",
        }

        for item in items:
            for key, value in mapping_keyword.items():
                if key in item and key != value:
                    item[value] = item.pop(key)

    async def _extract_single_link(self, link: str) -> list[dict[str, Any]]:
        await self.page.goto(link, wait_until="domcontentloaded", timeout=self.navigation_timeout_ms)
        await self.page.wait_for_timeout(2000)

        await self._close_popup()
        await self._open_financial_statement()
        await self.scroll_page()

        await self.page.wait_for_selector("table.border-separate")
        html_content = await self.page.content()

        soup = BeautifulSoup(html_content, "html.parser")
        table = soup.find("table", class_=lambda x: x and "border-separate" in x)
        if not table:
            print("Không tìm thấy bảng dữ liệu!")
            raise ValueError("Không tìm thấy bảng dữ liệu!")

        stock_id = link.split("/")[-1]

        # The header is ["Khoản mục", "", "Q1/2026", "Q2/2026", ..., "± cùng kỳ"];
        # keep the column index of every quarter so that values are read from the
        # matching cell regardless of the extra leading/trailing columns.
        quarter_columns: list[tuple[int, str, int]] = []
        header_cells = table.find("thead").find_all("th")
        for column_index, th in enumerate(header_cells):
            text = th.get_text(strip=True)
            if not text.startswith("Q"):
                continue
            quarter, year = text.replace("/", " ").split()
            quarter_columns.append((column_index, quarter, int(year)))

        quarter_keys: list[tuple[str, int, str]] = [
            (stock_id, year, quarter) for _, quarter, year in quarter_columns
        ]

        data_by_quarter: dict[tuple[str, int, str], dict[str, Any]] = {
            (sid, year, quarter): {"stock_id": sid, "year": year, "quarter": quarter}
            for sid, year, quarter in quarter_keys
        }

        rows = table.find("tbody").find_all("tr")
        for row in rows:
            cells = row.find_all("td")
            if not quarter_columns or len(cells) <= quarter_columns[-1][0]:
                continue

            indicator_name_raw = cells[0].get_text(" ", strip=True)
            indicator_name_raw = " ".join(indicator_name_raw.split())
            indicator_name = indicator_name_raw.lstrip("-+ ").rstrip()
            if not indicator_name:
                continue

            unique_indicator_name = indicator_name
            if quarter_keys:
                sid0, year0, quarter0 = quarter_keys[0]
                existing0 = data_by_quarter[(sid0, year0, quarter0)]
                if unique_indicator_name in existing0:
                    suffix = 2
                    while f"{indicator_name} ({suffix})" in existing0:
                        suffix += 1
                    unique_indicator_name = f"{indicator_name} ({suffix})"

            for column_index, quarter, year in quarter_columns:
                value = cells[column_index].get_text(strip=True)
                data_by_quarter[(stock_id, year, quarter)][unique_indicator_name] = value

        final_result = [data_by_quarter[key] for key in quarter_keys]
        self._map_keys(final_result)
        return final_result

    async def crawl_pages(self, links: list[str], **kwargs: Any) -> AsyncIterator[list[dict[str, Any]]]:
        await self._init_crawler()
        try:
            for link in links:
                print(f"Processing link: {link}")
                items = await self._extract_single_link(link)
                batch: list[dict[str, Any]] = [
                    {k: self._parse_string_to_int(v) for k, v in item.items()} for item in items
                ]
                print(f"Success extract from link: {link}")
                yield batch 
        finally:
            await self._close_crawler()

    async def extract(self, links: list[str], **kwargs: Any) -> AsyncIterator[list[dict[str, Any]]]:
        async for batch in self.crawl_pages(links, **kwargs):
            yield batch
