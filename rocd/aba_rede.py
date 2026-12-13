"""Painel, caixa "Tempo exato pela rede" (fica no topo da aba Buffs)."""

import time
import tkinter as tk
from tkinter import messagebox, ttk

from .config import ARQ_APP, NOME_APP, registrar
from .dados import gravar_json
from .rede import (BLOQUEADA, DESLIGADA, ESTADOS, OK, SEM_ADMIN, eh_admin, liberar_firewall,
                   reabrir_como_admin)


class AbaRede:
    """Métodos do Painel (leitura do tempo dos buffs pela rede)."""

    def _montar_rede(self, pai):
        fr = ttk.LabelFrame(pai, text="Tempo exato pela rede")
        fr.pack(fill="x", padx=6, pady=(6, 2))
        lin = ttk.Frame(fr)
        lin.pack(fill="x", padx=8, pady=(6, 2))
        self.var_rede = tk.BooleanVar(value=bool(self.app_cfg.get("rede_buffs")))
        self.dica(ttk.Checkbutton(lin, text="Ler o tempo dos buffs pelos pacotes do jogo",
                                  variable=self.var_rede, command=self._on_rede),
                  "O servidor do jogo avisa o cliente quando um buff começa e quanto tempo ele "
                  "dura. Com isto ligado, o programa lê esse aviso (só escuta, não envia nada) "
                  "e o tempo fica exato. Só olha os buffs desta lista e só do seu personagem. "
                  "Precisa abrir o programa como administrador.").pack(side="left")
        self.lbl_rede = self.etiqueta_estado(lin)
        self.lbl_rede.pack(side="left", padx=10)
        self.bt_rede_admin = self.bt(lin, "Abrir como administrador", "escudo", self.abrir_como_admin,
                                     amarelo=True)
        self.bt_rede_fw = self.bt(lin, "Liberar no firewall", "escudo", self.liberar_firewall,
                                  amarelo=True)
        self.bt_rede_aid = self.bt(lin, "Reconhecer de novo", "radar", self.reconhecer_personagem)
        self.dica(self.bt_rede_aid, "Trocou de personagem e os tempos sumiram? Esquece o personagem "
                                    "salvo; use um buff da lista para o programa reconhecer.")
        self.lbl_rede_txt = ttk.Label(fr, style="Dica.TLabel", wraplength=760, justify="left")
        self.lbl_rede_txt.pack(anchor="w", padx=8, pady=(0, 6))
        self._rede_ult = None
        self._rede_avisou = False

    def _on_rede(self):
        ligar = bool(self.var_rede.get())
        self.app_cfg["rede_buffs"] = ligar
        gravar_json(ARQ_APP, self.app_cfg)
        self.rede.ligar(ligar)
        self._rede_avisou = False
        if ligar and not eh_admin():
            self.abrir_como_admin(perguntar=True)
        self.atualizar_rede_ui()

    def atualizar_rede_ui(self):
        """Etiqueta, texto e botões conforme o estado da escuta (chamado a cada ~0,5 s)."""
        if not hasattr(self, "lbl_rede"):
            return
        est = self.rede.avaliar(time.monotonic())
        if est == self._rede_ult:
            return
        self._rede_ult = est
        texto, tipo, detalhe = ESTADOS[est]
        self.pintar_estado(self.lbl_rede, texto, tipo, detalhe)
        self.lbl_rede_txt.config(text="" if est in (DESLIGADA, OK) else detalhe)
        for bt, mostrar in ((self.bt_rede_admin, est == SEM_ADMIN),
                            (self.bt_rede_fw, est == BLOQUEADA),
                            (self.bt_rede_aid, est != DESLIGADA and bool(self.rede.aid))):
            if mostrar and not bt.winfo_ismapped():
                bt.pack(side="left", padx=4)
            elif not mostrar and bt.winfo_ismapped():
                bt.pack_forget()
        if est in (SEM_ADMIN, BLOQUEADA):
            self.status(f"Tempo pela rede: {texto.lower()}. Veja a aba Buffs.")
            if not self._rede_avisou and self.overlay.ativo:
                self._rede_avisou = True       # 1 aviso por vez que liga; o resto fica na etiqueta
                self.win.after(100, lambda: messagebox.showwarning(NOME_APP, detalhe, parent=self.win))
        elif est == OK:
            self._rede_avisou = False

    def abrir_como_admin(self, perguntar=False):
        if perguntar and not messagebox.askyesno(
                NOME_APP, "Para ler o tempo dos buffs pela rede, o programa precisa estar aberto "
                          "como administrador.\n\nAbrir de novo como administrador agora?",
                parent=self.win):
            return
        self.salvar_agora()
        gravar_json(ARQ_APP, self.app_cfg)
        if reabrir_como_admin():
            registrar("Rede: reabrindo como administrador.")
            self.sair()
        else:
            self.status("O Windows não abriu como administrador (pedido cancelado?).")

    def liberar_firewall(self):
        ips = {ip for ip, _ in self.rede.servidores}
        ok, msg = liberar_firewall(ips)
        registrar(f"Rede: liberar no firewall ({sorted(ips)}): {msg}")
        self.status(msg if ok else f"Firewall: {msg}")
        if not ok:
            messagebox.showerror(NOME_APP, msg, parent=self.win)

    def reconhecer_personagem(self):
        self.rede.definir_aid(None)
        if self.perfil is not None:
            self.perfil.pop("aid_rede", None)
            self.salvar_depois()
        self.status("Use um buff da lista no jogo para o programa reconhecer o personagem.")
