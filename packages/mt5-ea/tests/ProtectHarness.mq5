//+------------------------------------------------------------------+
//| Strategy Tester harness for GteProtect.mqh. No API, no WebRequest:|
//| it opens positions itself, registers them the way GteOrders does, |
//| and runs the real protection code on every tick.                  |
//|                                                                   |
//| Cases (EURUSD, any recent month, 1-minute OHLC):                  |
//|  A  0.10 lots, trigger 0.3R -> half closed once, stop to entry    |
//|  B  restart after A's close: its record is wiped -> no 2nd close  |
//|  C  0.01 lots (can't split) -> stop moved only                    |
//| Results are printed as "HARNESS ..." lines; PASS/FAIL at the end. |
//+------------------------------------------------------------------+
#property strict

input string InpApiUrl = "";
input string InpApiKey = "";
input string InpBridgeFolder = "";
input long   InpMagic = 20261120;
input int    InpSlippagePoints = 50;

#include <Trade\Trade.mqh>
#include "..\GteState.mqh"
#include "..\GteProtect.mqh"

CTrade harnessTrade;
bool opened = false;
bool restarted = false;
bool reportedC = false;
int failures = 0;

void Check(const bool ok, const string what)
  {
   Print("HARNESS ", ok ? "ok   " : "FAIL ", what);
   if(!ok)
      failures++;
  }

ulong Open(const long signalId, const double lots)
  {
   MqlTick tick;
   SymbolInfoTick(_Symbol, tick);
   double risk = 0.0010; // 10 pips
   double sl = NormalizeDouble(tick.ask - risk, _Digits);
   double tp = NormalizeDouble(tick.ask + 2 * risk, _Digits);
   harnessTrade.SetExpertMagicNumber(InpMagic);
   if(!harnessTrade.Buy(lots, _Symbol, 0.0, sl, tp, "GTE-" + IntegerToString(signalId))
      || harnessTrade.ResultRetcode() != TRADE_RETCODE_DONE)
      return 0; // market closed: try again on a later tick
   ulong ticket = harnessTrade.ResultOrder();
   GteSet("sl", signalId, sl);
   GteSet("tp", signalId, tp);
   GteSet("pos", signalId, (double)ticket);
   return ticket;
  }

int OnInit()
  {
   GlobalVariablesDeleteAll("GTE_");
   GlobalVariableSet(GTE_CFG_ON, 1.0);
   GlobalVariableSet(GTE_CFG_FRAC, 0.5);
   GlobalVariableSet(GTE_CFG_TRIG, 0.3);
   GlobalVariableSet(GTE_CFG_STOP, 0.0);
   Print("HARNESS hedging=", GteIsHedging());
   return INIT_SUCCEEDED;
  }

void OnTick()
  {
   if(!opened)
     {
      if(!GteHas("pos", 1))
         Open(1, 0.10);
      if(!GteHas("pos", 3))
         Open(3, 0.01);
      opened = GteHas("pos", 1) && GteHas("pos", 3);
      return;
     }
   GteProtectAll();

   // B: once A is protected, wipe its close record as a crash would, and
   // run protection again: the lower volume must stop a second close.
   if(!restarted && GteHas("plots", 1))
     {
      double before = PositionSelectByTicket((ulong)GteGet("pos", 1)) ? PositionGetDouble(POSITION_VOLUME) : -1;
      GlobalVariableDel(GteKey("plots", 1));
      GlobalVariableDel(GteKey("pprice", 1));
      GteProtectAll();
      GteProtectAll();
      double after = PositionSelectByTicket((ulong)GteGet("pos", 1)) ? PositionGetDouble(POSITION_VOLUME) : -1;
      Check(MathAbs(after - before) < 1e-8, StringFormat("B restart: volume %.2f -> %.2f (no second close)", before, after));
      Check(MathAbs(GteGet("plots", 1) - 0.05) < 1e-8, StringFormat("B restart: recovered plots %.2f", GteGet("plots", 1)));
      restarted = true;
      Report(1, "A", 0.05, true);
     }
   if(!reportedC && GteHas("plots", 3) && PositionSelectByTicket((ulong)GteGet("pos", 3))
      && PositionGetDouble(POSITION_SL) >= PositionGetDouble(POSITION_PRICE_OPEN) - _Point / 2)
     {
      Report(3, "C", 0.01, true);
      Check(GteGet("plots", 3) == 0.0, "C nothing closed (too small to split)");
      reportedC = true;
     }
  }

void Report(const long signalId, const string name, const double wantVolume, const bool wantStopAtEntry)
  {
   ulong ticket = (ulong)GteGet("pos", signalId);
   bool triggered = GteHas("prot", signalId);
   if(PositionSelectByTicket(ticket))
     {
      double volume = PositionGetDouble(POSITION_VOLUME);
      double open = PositionGetDouble(POSITION_PRICE_OPEN);
      double sl = PositionGetDouble(POSITION_SL);
      Check(triggered, name + " triggered");
      Check(MathAbs(volume - wantVolume) < 1e-8, StringFormat("%s volume %.2f (want %.2f)", name, volume, wantVolume));
      Check(!wantStopAtEntry || MathAbs(sl - open) < _Point, StringFormat("%s stop %.5f, entry %.5f", name, sl, open));
     }
   else
     {
      // closed before the end: check the deals instead
      HistorySelectByPosition(ticket);
      double out = 0.0;
      int outs = 0;
      for(int i = 0; i < HistoryDealsTotal(); i++)
        {
         ulong deal = HistoryDealGetTicket(i);
         if(HistoryDealGetInteger(deal, DEAL_ENTRY) == DEAL_ENTRY_OUT)
           { out += HistoryDealGetDouble(deal, DEAL_VOLUME); outs++; }
        }
      Print(StringFormat("HARNESS %s closed: %d OUT deals, %.2f lots out, plots %.2f",
                         name, outs, out, GteGet("plots", signalId)));
      Check(triggered, name + " triggered before it closed");
     }
  }

void OnDeinit(const int reason)
  {
   Check(restarted, "A reached the trigger during the test");
   Check(reportedC, "C reached the trigger during the test");
   Print(failures == 0 ? "HARNESS RESULT PASS" : StringFormat("HARNESS RESULT FAIL (%d)", failures));
  }
