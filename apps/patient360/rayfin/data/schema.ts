import { AskChat } from './AskChat.js';
import { AskFolder } from './AskFolder.js';
import { AskTurn } from './AskTurn.js';
import { TumorBoardNote } from './TumorBoardNote.js';

export type AppSchema = {
  TumorBoardNote: TumorBoardNote;
  AskFolder: AskFolder;
  AskChat: AskChat;
  AskTurn: AskTurn;
};

export const schema = [TumorBoardNote, AskFolder, AskChat, AskTurn];
