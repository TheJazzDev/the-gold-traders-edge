//+------------------------------------------------------------------+
//| Write the account's open positions to <Common>\Files\gte_export\ |
//| positions.csv (read-only: changes nothing on the account). Used  |
//| to log the user's manual trades next to the bot's.               |
//+------------------------------------------------------------------+
#property strict

void OnStart()
  {
   // positions arrive only after the terminal has logged in and synced
   for(int i = 0; i < 60 && !TerminalInfoInteger(TERMINAL_CONNECTED); i++)
      Sleep(1000);
   Sleep(5000);
   int file = FileOpen("gte_export\\positions.csv", FILE_WRITE | FILE_CSV | FILE_ANSI | FILE_COMMON, ',');
   if(file == INVALID_HANDLE)
     {
      Print("POSITIONS cannot write file ", GetLastError());
      return;
     }
   FileWrite(file, "account", "ticket", "symbol", "type", "volume", "open_time_server", "price_open",
             "sl", "tp", "price_now", "profit", "magic", "comment");
   for(int i = 0; i < PositionsTotal(); i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      FileWrite(file, AccountInfoInteger(ACCOUNT_LOGIN), (long)ticket, PositionGetString(POSITION_SYMBOL),
                PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? "BUY" : "SELL",
                DoubleToString(PositionGetDouble(POSITION_VOLUME), 2),
                TimeToString((datetime)PositionGetInteger(POSITION_TIME), TIME_DATE | TIME_SECONDS),
                PositionGetDouble(POSITION_PRICE_OPEN), PositionGetDouble(POSITION_SL),
                PositionGetDouble(POSITION_TP), PositionGetDouble(POSITION_PRICE_CURRENT),
                DoubleToString(PositionGetDouble(POSITION_PROFIT), 2), PositionGetInteger(POSITION_MAGIC),
                PositionGetString(POSITION_COMMENT));
     }
   FileClose(file);
   Print("POSITIONS written: ", PositionsTotal());
  }
