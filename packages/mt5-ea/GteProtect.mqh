//+------------------------------------------------------------------+
//| Trade protection: once a position is far enough in profit, close |
//| part of it and move the stop on the rest (default: half at +0.5R,|
//| rest to entry). Same rule as the engine's trading/protection.py. |
//|                                                                  |
//| The rule comes from the API's PROTECT line and is kept in        |
//| terminal globals, so it still works when the API is unreachable. |
//| Per signal:                                                      |
//|   prot   -> triggered (recorded before anything is closed)       |
//|   pvol   -> volume at the trigger: below it, the close happened  |
//|   pfrac / ptry -> share to close, attempts so far                |
//|   pstop  -> the stop the rest should have                        |
//|   plots / pprice -> what was closed (set when done), for the report|
//|   prep   -> the /protect report was accepted                     |
//+------------------------------------------------------------------+
#ifndef GTE_PROTECT_MQH
#define GTE_PROTECT_MQH

#include <Trade\Trade.mqh>
#include "GteHttp.mqh"
#include "GteState.mqh"

CTrade gteProtectTrade;

#define GTE_CFG_ON   "GTE_cfg_on"
#define GTE_CFG_FRAC "GTE_cfg_frac"
#define GTE_CFG_TRIG "GTE_cfg_trig"
#define GTE_CFG_STOP "GTE_cfg_stop"

double GteCfg(const string name, const double fallback)
  {
   return GlobalVariableCheck(name) ? GlobalVariableGet(name) : fallback;
  }

// Saves a PROTECT|on|fraction|trigger|stop line. Out-of-range values are ignored.
void GteSaveProtection(const string &parts[])
  {
   double on = StringToDouble(parts[1]);
   double frac = StringToDouble(parts[2]);
   double trig = StringToDouble(parts[3]);
   double stop = StringToDouble(parts[4]);
   if(frac <= 0.0 || frac >= 1.0 || trig <= 0.0 || trig > 3.0 || stop < -1.0 || stop >= trig)
     {
      Print("GTE: ignoring a protection rule out of range: ", frac, " ", trig, " ", stop);
      return;
     }
   GlobalVariableSet(GTE_CFG_ON, on > 0.5 ? 1.0 : 0.0);
   GlobalVariableSet(GTE_CFG_FRAC, frac);
   GlobalVariableSet(GTE_CFG_TRIG, trig);
   GlobalVariableSet(GTE_CFG_STOP, stop);
  }

// Largest volume <= volume * fraction on the lot step, or 0 when either
// part would be below the minimum lot.
double GteSplitLots(const string symbol, const double volume, const double fraction)
  {
   double step = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);
   double minLot = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN);
   if(step <= 0.0)
      return 0.0;
   double lots = MathFloor(volume * fraction / step + 1e-9) * step;
   if(lots < minLot - 1e-9 || volume - lots < minLot - 1e-9)
      return 0.0;
   return NormalizeDouble(lots, 8);
  }

// Moves the stop to `target` if that is less risk than now and the broker
// allows it this close to the price. True when the stop is at or past target.
bool GteEnsureStop(const ulong ticket, const double target)
  {
   if(!PositionSelectByTicket(ticket))
      return true;
   string symbol = PositionGetString(POSITION_SYMBOL);
   bool isBuy = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
   double current = PositionGetDouble(POSITION_SL);
   double tp = PositionGetDouble(POSITION_TP);
   int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   double point = SymbolInfoDouble(symbol, SYMBOL_POINT);
   double stop = NormalizeDouble(target, digits);

   if(current > 0.0 && (isBuy ? current >= stop : current <= stop))
      return true; // already there or better: never move it back

   MqlTick tick;
   if(!SymbolInfoTick(symbol, tick))
      return false;
   double minDistance = SymbolInfoInteger(symbol, SYMBOL_TRADE_STOPS_LEVEL) * point;
   bool allowed = isBuy ? stop <= tick.bid - minDistance : stop >= tick.ask + minDistance;
   if(!allowed)
      return false; // too close to the price right now; try again later

   gteProtectTrade.SetExpertMagicNumber(InpMagic);
   if(gteProtectTrade.PositionModify(ticket, stop, tp))
      return true;
   Print("GTE: could not move the stop on ", ticket, ": ", gteProtectTrade.ResultRetcodeDescription());
   return false;
  }

#define GTE_PROTECT_MAX_TRIES 30

bool GteIsHedging()
  {
   return AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING;
  }

// Close `lots` of the position. Hedging: close part of that ticket.
// Netting: an opposite deal of `lots` reduces the one net position.
bool GteClosePart(const ulong ticket, const string symbol, const bool isBuy, const double lots, double &price)
  {
   gteProtectTrade.SetExpertMagicNumber(InpMagic);
   gteProtectTrade.SetDeviationInPoints(InpSlippagePoints);
   gteProtectTrade.SetTypeFillingBySymbol(symbol); // CTrade defaults to FOK, which not every symbol allows
   bool done = GteIsHedging()
               ? gteProtectTrade.PositionClosePartial(ticket, lots)
               : (isBuy ? gteProtectTrade.Sell(lots, symbol) : gteProtectTrade.Buy(lots, symbol));
   uint retcode = gteProtectTrade.ResultRetcode();
   if(!done || (retcode != TRADE_RETCODE_DONE && retcode != TRADE_RETCODE_DONE_PARTIAL))
     {
      Print("GTE: partial close failed on ", ticket, ": ", retcode, " ", gteProtectTrade.ResultRetcodeDescription());
      return false;
     }
   if(gteProtectTrade.ResultPrice() > 0.0)
      price = gteProtectTrade.ResultPrice();
   return true;
  }

// The partial close, retried until it goes through. The position's volume
// is the source of truth: once it is below the volume at the trigger
// (pvol) the close happened, even if a restart lost the record of it, so
// it is never sent twice.
void GteFinishClose(const long signalId, const ulong ticket, const string symbol, const bool isBuy,
                    const double frac)
  {
   double volume = PositionGetDouble(POSITION_VOLUME);
   double startVolume = GteGet("pvol", signalId);
   MqlTick tick;
   double price = SymbolInfoTick(symbol, tick) ? (isBuy ? tick.bid : tick.ask) : 0.0;
   double step = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);

   if(volume < startVolume - step / 2.0)
     {
      GteSet("plots", signalId, startVolume - volume); // closed earlier; the record was lost
      GteSet("pprice", signalId, price > 0.0 ? price : PositionGetDouble(POSITION_PRICE_OPEN));
      return;
     }
   double lots = GteSplitLots(symbol, startVolume, frac);
   if(lots <= 0.0 || GteGet("ptry", signalId) >= GTE_PROTECT_MAX_TRIES)
     {
      if(lots > 0.0)
         Print("GTE: giving up the partial close on ", ticket, " after ", GTE_PROTECT_MAX_TRIES, " tries");
      GteSet("plots", signalId, 0.0); // too small to split, or the broker keeps refusing: stop move only
      GteSet("pprice", signalId, price > 0.0 ? price : PositionGetDouble(POSITION_PRICE_OPEN));
      return;
     }
   GteSet("ptry", signalId, GteGet("ptry", signalId) + 1.0);
   if(GteClosePart(ticket, symbol, isBuy, lots, price))
     {
      GteSet("plots", signalId, lots);
      GteSet("pprice", signalId, price);
      Print("GTE: signal ", signalId, " protected: closed ", lots, " lots at ", price);
     }
  }

void GteProtectOne(const long signalId, const ulong ticket, const bool ruleOn, const double frac,
                   const double trig, const double stopR)
  {
   if(!PositionSelectByTicket(ticket))
      return;
   string symbol = PositionGetString(POSITION_SYMBOL);
   bool isBuy = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
   double open = PositionGetDouble(POSITION_PRICE_OPEN);
   double risk = MathAbs(open - GteGet("sl", signalId)); // the stop it was opened with
   if(risk <= 0.0)
      return;

   if(GteHas("prot", signalId))
     {
      // Already triggered: finish whatever is left, even if the rule has
      // been switched off since (the trade was protected under it).
      if(!GteHas("plots", signalId))
         GteFinishClose(signalId, ticket, symbol, isBuy, GteGet("pfrac", signalId));
      if(PositionSelectByTicket(ticket))
         GteEnsureStop(ticket, GteGet("pstop", signalId));
      return;
     }
   if(!ruleOn)
      return;

   MqlTick tick;
   if(!SymbolInfoTick(symbol, tick))
      return;
   double move = isBuy ? tick.bid - open : open - tick.ask;
   if(move < trig * risk)
      return;

   GteSet("pstop", signalId, isBuy ? open + stopR * risk : open - stopR * risk);
   GteSet("pfrac", signalId, frac);
   GteSet("pvol", signalId, PositionGetDouble(POSITION_VOLUME));
   GteSet("prot", signalId, (double)TimeCurrent()); // recorded before anything is closed
   GteFinishClose(signalId, ticket, symbol, isBuy, frac);
   if(PositionSelectByTicket(ticket))
      GteEnsureStop(ticket, GteGet("pstop", signalId));
  }

void GteProtectAll()
  {
   bool ruleOn = GteCfg(GTE_CFG_ON, 1.0) >= 0.5;
   double frac = GteCfg(GTE_CFG_FRAC, 0.5);
   double trig = GteCfg(GTE_CFG_TRIG, 0.5);
   double stopR = GteCfg(GTE_CFG_STOP, 0.0);

   long signalIds[];
   int count = GteTrackedSignals(signalIds);
   for(int i = 0; i < count; i++)
      GteProtectOne(signalIds[i], (ulong)GteGet("pos", signalIds[i]), ruleOn, frac, trig, stopR);
  }

// Repeated every cycle until the API answers.
bool GteReportProtect(const long signalId)
  {
   string json = "{\"lots_closed\":" + GteNumber(GteGet("plots", signalId))
                 + ",\"price\":" + GteNumber(GteGet("pprice", signalId))
                 + ",\"new_stop\":" + GteNumber(GteGet("pstop", signalId)) + "}";
   string response;
   int status = GtePost("/v1/ea/orders/" + IntegerToString(signalId) + "/protect", json, response);
   return status == 200 || status == 404;
  }

#endif
