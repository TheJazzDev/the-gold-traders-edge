//+------------------------------------------------------------------+
//| Tell the API what the broker did: the fill, then the close.      |
//| Each report is repeated every cycle until the API answers.       |
//+------------------------------------------------------------------+
#ifndef GTE_REPORTS_MQH
#define GTE_REPORTS_MQH

#include "GteHttp.mqh"
#include "GteState.mqh"
#include "GteProtect.mqh"

// Money lost if the position's opening stop is hit, in account currency.
double GteRiskMoney(const ulong deal, const long signalId)
  {
   ENUM_ORDER_TYPE type = HistoryDealGetInteger(deal, DEAL_TYPE) == DEAL_TYPE_BUY ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   double loss = 0.0;
   if(!OrderCalcProfit(type, HistoryDealGetString(deal, DEAL_SYMBOL), HistoryDealGetDouble(deal, DEAL_VOLUME),
                       HistoryDealGetDouble(deal, DEAL_PRICE), GteGet("sl", signalId), loss))
      return 0.0;
   return MathAbs(loss);
  }

bool GteReportFill(const long signalId, const ulong ticket)
  {
   if(!HistorySelectByPosition(ticket))
      return false;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0 || HistoryDealGetInteger(deal, DEAL_ENTRY) != DEAL_ENTRY_IN)
         continue;
      string json = "{\"ticket\":" + IntegerToString((long)ticket)
                    + ",\"lots\":" + GteNumber(HistoryDealGetDouble(deal, DEAL_VOLUME))
                    + ",\"entry_price\":" + GteNumber(HistoryDealGetDouble(deal, DEAL_PRICE))
                    + ",\"stop_loss\":" + GteNumber(GteGet("sl", signalId))
                    + ",\"take_profit\":" + GteNumber(GteGet("tp", signalId))
                    + ",\"broker_symbol\":\"" + GteJsonText(HistoryDealGetString(deal, DEAL_SYMBOL)) + "\""
                    + (GteRiskMoney(deal, signalId) > 0.0 ? ",\"risk_money\":" + GteNumber(GteRiskMoney(deal, signalId)) : "")
                    + ",\"account\":\"" + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + "\"}";
      string response;
      int status = GtePost("/v1/ea/orders/" + IntegerToString(signalId) + "/fill", json, response);
      return status == 200 || status == 404;
     }
   return false; // the opening deal is not in history yet
  }

string GteCloseReason(const long dealReason)
  {
   if(dealReason == DEAL_REASON_SL)
      return "sl";
   if(dealReason == DEAL_REASON_TP)
      return "tp";
   if(dealReason == DEAL_REASON_CLIENT || dealReason == DEAL_REASON_MOBILE || dealReason == DEAL_REASON_WEB)
      return "manual";
   return "other";
  }

bool GteReportClose(const long signalId, const ulong ticket)
  {
   if(!HistorySelectByPosition(ticket))
      return false;
   double profit = 0.0;
   double exitPrice = 0.0;
   string closeReason = "";
   double volumeIn = 0.0, volumeOut = 0.0;
   for(int i = 0; i < HistoryDealsTotal(); i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0)
         continue;
      profit += HistoryDealGetDouble(deal, DEAL_PROFIT) + HistoryDealGetDouble(deal, DEAL_SWAP)
                + HistoryDealGetDouble(deal, DEAL_COMMISSION);
      if(HistoryDealGetInteger(deal, DEAL_ENTRY) == DEAL_ENTRY_IN)
         volumeIn += HistoryDealGetDouble(deal, DEAL_VOLUME);
      if(HistoryDealGetInteger(deal, DEAL_ENTRY) == DEAL_ENTRY_OUT)
        {
         volumeOut += HistoryDealGetDouble(deal, DEAL_VOLUME);
         exitPrice = HistoryDealGetDouble(deal, DEAL_PRICE);
         closeReason = GteCloseReason(HistoryDealGetInteger(deal, DEAL_REASON));
        }
     }
   // A protection close is an earlier OUT deal, so wait until the OUT
   // volume covers the IN volume: only then is the final deal in history.
   if(closeReason == "" || volumeOut < volumeIn - 1e-8)
      return false;

   string json = "{\"exit_price\":" + GteNumber(exitPrice) + ",\"profit\":" + GteNumber(profit)
                 + ",\"close_reason\":\"" + closeReason + "\"}";
   string response;
   int status = GtePost("/v1/ea/orders/" + IntegerToString(signalId) + "/close", json, response);
   return status == 200 || status == 404;
  }

void GteSendReports()
  {
   long signalIds[];
   int count = GteTrackedSignals(signalIds);
   for(int i = 0; i < count; i++)
     {
      long signalId = signalIds[i];
      ulong ticket = (ulong)GteGet("pos", signalId);

      if(GteGet("rep", signalId) < 1.0)
        {
         if(!GteReportFill(signalId, ticket))
            continue;
         GteSet("rep", signalId, 1.0);
        }
      if(GteHas("plots", signalId) && !GteHas("prep", signalId) && GteReportProtect(signalId))
         GteSet("prep", signalId, 1.0);
      if(!PositionSelectByTicket(ticket) && GteReportClose(signalId, ticket))
        {
         Print("GTE: signal ", signalId, " closed and reported");
         GteMarkDone(signalId);
        }
     }
  }

#endif
