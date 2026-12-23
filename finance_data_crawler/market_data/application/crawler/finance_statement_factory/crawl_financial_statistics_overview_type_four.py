from finance_data_crawler.shared.application.crawler.base import BasePlaywrightCrawler
from typing import Any, Callable, ClassVar, TypeVar
from bs4 import BeautifulSoup
from typing import Any, AsyncIterator

TProduct = TypeVar("TProduct", bound=BasePlaywrightCrawler)

class CrawlFinancialStatisticsOverviewTypeFour(BasePlaywrightCrawler):
    def __init__(self, headless: bool = True) -> None:
        super().__init__(headless=headless)

    async def scroll_page(self):
        pass

    def _parse_string_to_float(self, value: Any) -> Any:
        if value is None:
            return 0

        if isinstance(value, (int, float)):
            return value

        if isinstance(value, str):
            cleaned = value.strip()
            # FireAnt decorates some ratio cells with trend arrows and a percent
            # sign (e.g. "27,9%▲"); strip them before parsing the number.
            cleaned = cleaned.replace("▲", "").replace("▼", "").replace("%", "").strip()
            # Empty cells use typographic dashes: the unicode minus sign "−"
            # (U+2212) plus en/em dashes. Normalise them to the ASCII hyphen.
            cleaned = cleaned.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
            if cleaned in ("", "-"):
                return 0

            # FireAnt renders numbers in Vietnamese locale: "." as the thousands
            # separator and "," as the decimal separator (e.g. "4.986").
            cleaned = cleaned.replace(".", "").replace(",", ".")
            try:
                return float(cleaned)
            except ValueError:
                return value
        else:
            raise ValueError(f"Expected str or float, got {type(value)}")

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

        chi_so_tai_chinh_tab = self.page.get_by_role("tab", name="Chỉ số tài chính", exact=True).first
        await chi_so_tai_chinh_tab.wait_for(state="visible", timeout=5000)
        await chi_so_tai_chinh_tab.click()
        await self.page.wait_for_timeout(1000)

        # The new UI defaults to yearly data; switch to quarters.
        quy_tab = self.page.get_by_role("tab", name="Quý", exact=True).first
        await quy_tab.wait_for(state="visible", timeout=5000)
        await quy_tab.click()
        await self.page.wait_for_timeout(1000)

    def _map_keys(self, items: list[dict[str, Any]]) -> None:
        mapping_keyword = {
            # Thông tin cấu trúc dữ liệu
            "stock_id": "stock_id",
            "year": "year",
            "quarter": "quarter",

            # Các chỉ số tài chính
            "P/E": "p_e",
            "P/S": "p_s",
            "P/B": "p_b",
            "EPS": "eps",
            "Tỷ lệ lãi ròng": "net_profit_margin",
            "YOEA Lợi suất tài sản sinh lãi": "yoea",
            "NIM Biên lãi ròng": "nim",
            "COF Chi phí vốn huy động": "cof",
            "LAR Cho vay/tổng tài sản": "lar",
            "LDR Cho vay/tiền gửi khách hàng": "ldr",
            "CLR Chi phí dự phòng/dư nợ cho vay": "clr",
            "CTA Chi phí hoạt động/tổng tài sản": "cta",
            "ELR Vốn chủ sở hữu/dư nợ cho vay": "elr",
            "ROA": "roa",
            "ROE": "roe",
            "CIR Chi phí hoạt động/tổng thu nhập hoạt động": "cir",
            "LLRL Dự phòng rủi ro/dư nợ cho vay": "llrl",
            "LLRNPL Dự phòng rủi ro/nợ xấu (bao phủ nợ xấu)": "llrnpl",
            "Tỷ lệ nợ xấu": "npl_ratio",
            "PCL Chi phí dự phòng/dư nợ cho vay bình quân": "pcl"
        }

        for item in items:
            for key, value in mapping_keyword.items():
                if key in item and key != value:
                    item[value] = item.pop(key)

    @staticmethod
    def _parse_quarter_label(label: str) -> tuple[str, int]:
        # Header labels look like "Q2/26" (2-digit year); older UI used a
        # 4-digit year, so handle both.
        quarter, year_text = label.split("/")
        year = int(year_text)
        if year < 100:
            year += 2000
        return quarter, year

    async def _extract_single_link(self, link: str) -> list[dict[str, Any]]:
        await self.page.goto(link, wait_until="domcontentloaded", timeout=self.navigation_timeout_ms)
        await self.page.wait_for_timeout(2000)

        await self._close_popup()
        await self._open_financial_statement()

        await self.page.wait_for_selector("table.border-separate")
        html_content = await self.page.content()

        soup = BeautifulSoup(html_content, "html.parser")
        tables = soup.select("table.border-separate")
        target_tables: list[Any] = []
        for candidate in tables:
            thead = candidate.find("thead")
            if not thead:
                continue
            header_cells = thead.find_all("th")
            if any(th.get_text(strip=True).startswith("Q") for th in header_cells):
                target_tables.append(candidate)

        if not target_tables:
            print("Không tìm thấy bảng dữ liệu!")
            raise ValueError("Không tìm thấy bảng dữ liệu!")

        stock_id = link.split("/")[-1]

        # Keep the column index of every quarter column: the new header adds
        # leading "Hiện tại"/"Ngành" columns and a trailing trend column, so the
        # quarter values are not necessarily the last cells of a row.
        quarter_label_to_key: dict[str, tuple[str, int, str]] = {}
        quarter_labels: list[str] = []
        for table in target_tables:
            header_cells = table.find("thead").find_all("th")
            for th in header_cells:
                label = th.get_text(strip=True)
                if not label.startswith("Q"):
                    continue
                if label in quarter_label_to_key:
                    continue
                quarter, year = self._parse_quarter_label(label)
                quarter_label_to_key[label] = (stock_id, year, quarter)
                quarter_labels.append(label)

        quarter_keys = [quarter_label_to_key[label] for label in quarter_labels]

        data_by_quarter: dict[tuple[str, int, str], dict[str, Any]] = {
            (sid, year, quarter): {"stock_id": sid, "year": year, "quarter": quarter}
            for sid, year, quarter in quarter_keys
        }

        representative_key = quarter_keys[0] if quarter_keys else None
        for table in target_tables:
            header_cells = table.find("thead").find_all("th")
            quarter_columns: list[tuple[int, str]] = []
            for column_index, th in enumerate(header_cells):
                label = th.get_text(strip=True)
                if label.startswith("Q"):
                    quarter_columns.append((column_index, label))

            tbody = table.find("tbody")
            if not tbody or not quarter_columns:
                continue

            rows = tbody.find_all("tr")
            for row in rows:
                cells = row.find_all("td")
                if len(cells) <= quarter_columns[-1][0]:
                    continue

                indicator_name_raw = cells[0].get_text(" ", strip=True)
                indicator_name_raw = " ".join(indicator_name_raw.split())
                indicator_name = indicator_name_raw.lstrip("-+ ").rstrip()
                if not indicator_name:
                    continue

                unique_indicator_name = indicator_name
                if representative_key:
                    existing0 = data_by_quarter[representative_key]
                    if unique_indicator_name in existing0:
                        suffix = 2
                        while f"{indicator_name} ({suffix})" in existing0:
                            suffix += 1
                        unique_indicator_name = f"{indicator_name} ({suffix})"

                for column_index, label in quarter_columns:
                    quarter_key = quarter_label_to_key.get(label)
                    if not quarter_key:
                        continue
                    value = cells[column_index].get_text(strip=True)
                    data_by_quarter[quarter_key][unique_indicator_name] = value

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
                    {k: self._parse_string_to_float(v) for k, v in item.items()} for item in items
                ]
                print(f"Success extract from link: {link}")
                yield batch 
        finally:
            await self._close_crawler()

    async def extract(self, links: list[str], **kwargs: Any) -> AsyncIterator[list[dict[str, Any]]]:
        async for batch in self.crawl_pages(links, **kwargs):
            yield batch
