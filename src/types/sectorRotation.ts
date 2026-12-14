export type SectorRotationWindow = "1w" | "1m" | "3m" | "intraday";

export interface SectorRotationRow {
  symbol: string;
  name: string;
  conid: number;
  rs_1w: number | null;
  rs_1m: number | null;
  rs_3m: number | null;
  rs_intraday: number | null;
  ret_1w: number | null;
  ret_1m: number | null;
  ret_3m: number | null;
  ret_intraday: number | null;
  session_date?: string | null;
  coverage?: "available" | "missing";
  source_as_of?: string | null;
  sector_ref?: string | null;
}
