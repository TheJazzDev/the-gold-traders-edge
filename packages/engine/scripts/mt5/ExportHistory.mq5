//+------------------------------------------------------------------+
//| Export the broker's 1-minute history to CSV, for research        |
//| (packages/engine/scripts/import_mt5_history.py reads it).        |
//| Writes <Common>\Files\gte_export\<SYMBOL>_m1.csv:                |
//|   time (UTC epoch seconds), open, high, low, close, tick_volume,  |
//|   spread (points)                                                 |
//| Times are converted from the broker's server time to UTC.         |
//| Run it as a startup script from a terminal with no chart profiles |
//| (see the README) so no trading EA starts alongside it.            |
//+------------------------------------------------------------------+
#property script_show_inputs
#property strict

input string InpSymbols = "EURUSD,GBPUSD,USDCAD,USDJPY,AUDUSD,NZDUSD,EURGBP,EURJPY,GBPJPY,USDCHF,XAUUSD";
// Run with only EURUSD: InpSymbols=EURUSD in a .set passed via ScriptParameters
input datetime InpFrom = D'2023.01.01 00:00';
input bool   InpSwapsOnly = false;          // only write gte_export\swaps.csv

// Server time minus UTC, in seconds, at a given server time. HFM runs on
// GMT+2 (GMT+3 while New York is on summer time); measured live, then
// applied with the US DST calendar so older bars convert correctly too.
int GteServerOffset(const datetime serverTime)
  {
   MqlDateTime t;
   TimeToStruct(serverTime, t);
   // US DST: second Sunday of March to first Sunday of November
   datetime mar = StringToTime(StringFormat("%d.03.01", t.year));
   datetime nov = StringToTime(StringFormat("%d.11.01", t.year));
   MqlDateTime m, n;
   TimeToStruct(mar, m);
   TimeToStruct(nov, n);
   datetime dstStart = mar + ((7 - m.day_of_week) % 7 + 7) * 86400;
   datetime dstEnd = nov + ((7 - n.day_of_week) % 7) * 86400;
   bool summer = serverTime >= dstStart && serverTime < dstEnd;
   return summer ? 3 * 3600 : 2 * 3600;
  }

bool ExportSymbol(const string symbol)
  {
   if(!SymbolSelect(symbol, true))
     {
      Print("EXPORT ", symbol, ": not available at this broker");
      return false;
     }
   datetime to = TimeCurrent();
   // ask for the whole range so the terminal downloads it from the server
   MqlRates rates[];
   int got = -1;
   for(int attempt = 0; attempt < 60; attempt++)
     {
      got = CopyRates(symbol, PERIOD_M1, InpFrom, to, rates);
      // "synchronized" can be reported before the server has sent recent
      // history; only accept data that reaches the last few days
      if(got > 0 && SeriesInfoInteger(symbol, PERIOD_M1, SERIES_SYNCHRONIZED)
         && rates[got - 1].time > to - 4 * 86400)
         break;
      Sleep(1000);
     }
   if(got <= 0)
     {
      Print("EXPORT ", symbol, ": no data (", GetLastError(), ")");
      return false;
     }
   string path = "gte_export\\" + symbol + "_m1.csv";
   int file = FileOpen(path, FILE_WRITE | FILE_CSV | FILE_ANSI | FILE_COMMON, ',');
   if(file == INVALID_HANDLE)
     {
      Print("EXPORT ", symbol, ": cannot write ", path, " (", GetLastError(), ")");
      return false;
     }
   int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   FileWrite(file, "time", "open", "high", "low", "close", "tick_volume", "spread");
   for(int i = 0; i < got; i++)
      FileWrite(file, (long)(rates[i].time - GteServerOffset(rates[i].time)),
                DoubleToString(rates[i].open, digits), DoubleToString(rates[i].high, digits),
                DoubleToString(rates[i].low, digits), DoubleToString(rates[i].close, digits),
                rates[i].tick_volume, rates[i].spread);
   FileClose(file);
   Print("EXPORT ", symbol, ": ", got, " bars ", TimeToString(rates[0].time), " .. ",
         TimeToString(rates[got - 1].time), " (server time)");
   return true;
  }

// Current overnight swap terms per symbol: mode, long, short, triple-swap day.
void ExportSwaps(const string &symbols[], const int count)
  {
   int file = FileOpen("gte_export\\swaps.csv", FILE_WRITE | FILE_CSV | FILE_ANSI | FILE_COMMON, ',');
   if(file == INVALID_HANDLE)
      return;
   FileWrite(file, "symbol", "swap_mode", "swap_long", "swap_short", "triple_day", "point", "contract_size");
   for(int i = 0; i < count; i++)
     {
      if(!SymbolSelect(symbols[i], true))
         continue;
      FileWrite(file, symbols[i], SymbolInfoInteger(symbols[i], SYMBOL_SWAP_MODE),
                DoubleToString(SymbolInfoDouble(symbols[i], SYMBOL_SWAP_LONG), 4),
                DoubleToString(SymbolInfoDouble(symbols[i], SYMBOL_SWAP_SHORT), 4),
                SymbolInfoInteger(symbols[i], SYMBOL_SWAP_ROLLOVER3DAYS),
                DoubleToString(SymbolInfoDouble(symbols[i], SYMBOL_POINT), 8),
                DoubleToString(SymbolInfoDouble(symbols[i], SYMBOL_TRADE_CONTRACT_SIZE), 2));
     }
   FileClose(file);
   Print("EXPORT swaps written");
  }

void OnStart()
  {
   Print("EXPORT server offset now: ", (int)(TimeTradeServer() - TimeGMT()), " s; max bars: ",
         TerminalInfoInteger(TERMINAL_MAXBARS));
   string symbols[];
   int count = StringSplit(InpSymbols, ',', symbols);
   if(InpSwapsOnly)
     {
      ExportSwaps(symbols, count); // only here, so a history run never overwrites it
      Print("EXPORT done");
      return;
     }
   for(int i = 0; i < count; i++)
      ExportSymbol(symbols[i]);
   Print("EXPORT done");
  }
