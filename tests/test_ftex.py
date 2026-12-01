import os
import struct
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

from conversor_ftex import atualizacao, bc7, ftex, kitserver


def imagem_teste(lado=256):
    img = Image.new('RGBA', (lado, lado), (200, 16, 46, 255))
    d = ImageDraw.Draw(img)
    for x in range(0, lado, 32):
        d.rectangle([x, 0, x + 15, lado], fill=(245, 245, 245, 255))
    d.ellipse([lado // 4, lado // 4, lado * 3 // 4, lado * 3 // 4], fill=(0, 120, 60, 255))
    for y in range(lado):  # degradê
        d.line([(0, y), (lado // 8, y)], fill=(y % 256, 255 - y % 256, 128, 255))
    d.rectangle([lado - 40, 0, lado, 40], fill=(0, 0, 0, 0))  # canto transparente
    return img


def ler(caminho):
    with open(caminho, 'rb') as f:
        return f.read()


def psnr(a, b):
    a = np.asarray(a, np.float64)
    b = np.asarray(b, np.float64)
    mse = ((a - b) ** 2).mean()
    return 99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse)


class TestFtex(unittest.TestCase):
    def test_ida_e_volta(self):
        img = imagem_teste(256)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 't.ftex')
            ftex.write_image(img, p)
            info = ftex.read_info(p)
            self.assertEqual((info['formato'], info['largura'], info['altura'], info['mipmaps']), (11, 256, 256, 9))
            self.assertGreater(psnr(img, ftex.read_image(p)), 38)

    def test_mipmaps_validos(self):
        img = imagem_teste(64)
        dados = ftex.encode_image(img)
        n = dados[16]
        for m in range(n):
            off, size, csize, idx, _, nchunks = struct.unpack('<IIIBBH', dados[0x40 + m * 16: 0x50 + m * 16])
            self.assertEqual(idx, m)
            self.assertLessEqual(off + csize, len(dados))
            lado = max(1, 64 >> m)
            self.assertEqual(size, max(1, (lado + 3) // 4) ** 2 * 16)

    def test_bloco_transparente(self):
        dados = bc7.encode(np.zeros((4, 4, 4), np.uint8))
        self.assertEqual(len(dados), 16)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 't.ftex')
            ftex.write_image(Image.new('RGBA', (16, 16), (0, 0, 0, 0)), p)
            self.assertEqual(ftex.read_image(p).getchannel('A').getextrema(), (0, 0))


class TestFormatosDeEntrada(unittest.TestCase):
    def test_jpg_e_webp(self):
        from conversor_ftex.app import converter_para_png, preparar_imagem
        img = imagem_teste(128).convert('RGB')
        with tempfile.TemporaryDirectory() as d:
            for ext, opcoes in (('jpg', {'quality': 95}), ('webp', {'quality': 95})):
                origem = os.path.join(d, 'camisa.' + ext)
                img.save(origem, **opcoes)
                # direto para FTEX
                saida = os.path.join(d, f'camisa_{ext}.ftex')
                ftex.write_image(preparar_imagem(origem, 0), saida)
                self.assertEqual(ftex.read_info(saida)['largura'], 128)
                self.assertGreater(psnr(img.convert('RGBA'), ftex.read_image(saida)), 28)
                # para PNG, sem sobrescrever um PNG que já existe
                png1 = converter_para_png(origem)
                png2 = converter_para_png(origem)
                self.assertTrue(png1.endswith('camisa.png'))
                self.assertTrue(png2.endswith('camisa (2).png'))
                self.assertEqual(Image.open(png2).size, (128, 128))
                os.remove(png1)
                os.remove(png2)


class TestKitserver(unittest.TestCase):
    def test_times_kits_e_backup(self):
        with tempfile.TemporaryDirectory() as d:
            ks = os.path.join(d, 'content', 'kit-server')
            kit = os.path.join(ks, 'Liga', 'Time A', 'p1')
            os.makedirs(kit)
            with open(os.path.join(ks, 'map.txt'), 'w', encoding='utf-8-sig') as f:
                f.write('# comentario\n123,"Liga\\Time A"\n999,"Liga\\Nao Existe"\n')
            with open(os.path.join(kit, 'config.txt'), 'w', encoding='utf-8') as f:
                f.write('KitFile=u0123p1   ; textura\r\n')
            with open(os.path.join(ks, 'Liga', 'Time A', 'order.ini'), 'w', encoding='utf-8') as f:
                f.write('p1\n')
            self.assertEqual(kitserver.achar_kit_server(d), os.path.normpath(ks))
            times = kitserver.carregar_times(ks)
            self.assertEqual([(t.id, t.existe) for t in times], [(999, False), (123, True)])
            kits = kitserver.carregar_kits(times[1])
            self.assertEqual(kits[0].kit_file, 'u0123p1')
            self.assertTrue(kits[0].em_uso)
            self.assertEqual([k.pasta for k in kits if k.novo], ['p2', 'g1'])
            ftex.write_image(imagem_teste(16), kits[0].ftex)
            original = ler(kits[0].ftex)
            self.assertIsNotNone(kitserver.fazer_backup(kits[0]))
            ftex.write_image(Image.new('RGBA', (16, 16), (1, 2, 3, 255)), kits[0].ftex)
            kitserver.restaurar_ultimo_backup(kits[0])
            self.assertEqual(ler(kits[0].ftex), original)

    def _kit_server(self, d):
        ks = os.path.join(d, 'kit-server')
        modelo = os.path.join(ks, 'Liga B', 'Modelo')
        for pasta, kit_file, numeros in (('p1', 'u0050p1', 'whi_back'), ('g1', 'u0050g1', 'bla_back')):
            os.makedirs(os.path.join(modelo, pasta))
            with open(os.path.join(modelo, pasta, 'config.txt'), 'w', encoding='utf-8', newline='') as f:
                f.write('; shirt parameters\r\nCollar=7                 ; 1 to 130\r\n'
                        f'KitFile={kit_file}\r\nKitFile_srm={kit_file}_srm\r\n'
                        f'BackNumbersFile={numeros}          ; numeros\r\nChestNumbersFile=\r\n')
            with open(os.path.join(modelo, pasta, numeros + '.ftex'), 'wb') as f:
                f.write(b'numeros')
        with open(os.path.join(modelo, 'order.ini'), 'w', encoding='utf-8-sig') as f:
            f.write('p1\r\n')
        with open(os.path.join(modelo, 'gk_order.ini'), 'w', encoding='utf-8-sig') as f:
            f.write('g1')
        with open(os.path.join(ks, 'map.txt'), 'w', encoding='utf-8') as f:
            f.write('50,"Liga B\\Modelo"\n'
                    '7, "Liga B\\Sem Pasta"   # comentario\n'
                    '8,"Outra\\Sem Aspa\n')
        return ks

    def test_lista_times_sem_pasta(self):
        with tempfile.TemporaryDirectory() as d:
            times = kitserver.carregar_times(self._kit_server(d))
            self.assertEqual([(t.caminho_rel, t.existe) for t in times],
                             [('Liga B\\Modelo', True), ('Liga B\\Sem Pasta', False), ('Outra\\Sem Aspa', False)])
            kits = kitserver.carregar_kits(times[1])
            self.assertEqual([(k.pasta, k.kit_file, k.novo) for k in kits],
                             [('p1', 'u0007p1', True), ('p2', 'u0007p2', True), ('g1', 'u0007g1', True)])

    def test_criar_registrar_e_remover_kit(self):
        with tempfile.TemporaryDirectory() as d:
            ks = self._kit_server(d)
            times = kitserver.carregar_times(ks)
            novo = times[1]
            kits = {k.pasta: k for k in kitserver.carregar_kits(novo)}

            # p2 primeiro, depois p1: no order.ini o p1 tem que ficar antes (é o 1º uniforme)
            for pasta in ('p2', 'p1', 'g1'):
                kit = kits[pasta]
                modelo = kitserver.achar_modelo(times, novo, pasta)
                self.assertEqual(os.path.basename(modelo.caminho), 'g1' if kit.goleiro else 'p1')
                kitserver.criar_kit(kit, modelo)
                ftex.write_image(imagem_teste(16), kit.ftex)
                kitserver.registrar_kit(kit)

            with open(os.path.join(novo.caminho, 'order.ini'), encoding='utf-8', newline='') as f:
                self.assertEqual(f.read(), 'p1\r\np2\r\n')
            with open(os.path.join(novo.caminho, 'gk_order.ini'), encoding='utf-8', newline='') as f:
                self.assertEqual(f.read(), 'g1\r\n')
            with open(os.path.join(novo.caminho, 'p2', 'config.txt'), encoding='utf-8', newline='') as f:
                cfg = f.read()
            self.assertIn('Collar=7                 ; 1 to 130\r\n', cfg)
            self.assertIn('KitFile=u0007p2\r\n', cfg)
            self.assertIn('KitFile_srm=\r\n', cfg)
            self.assertTrue(os.path.isfile(os.path.join(novo.caminho, 'p2', 'whi_back.ftex')))
            self.assertTrue(os.path.isfile(os.path.join(novo.caminho, 'g1', 'bla_back.ftex')))

            reais = kitserver.carregar_kits(novo)
            self.assertTrue(novo.existe)
            self.assertEqual([(k.pasta, k.em_uso, k.novo) for k in reais],
                             [('p1', True, False), ('p2', True, False), ('g1', True, False)])
            self.assertTrue(all(k.criado_pelo_conversor for k in reais))
            self.assertFalse(kitserver.carregar_kits(times[0])[0].criado_pelo_conversor)

            self.assertTrue(kitserver.remover_kit_criado(reais[0]))
            self.assertFalse(os.path.exists(reais[0].caminho))
            with open(os.path.join(novo.caminho, 'order.ini'), encoding='utf-8', newline='') as f:
                self.assertEqual(f.read(), 'p2\r\n')
            self.assertEqual([(k.pasta, k.novo) for k in kitserver.carregar_kits(novo)],
                             [('p2', False), ('g1', False), ('p1', True)])

    def test_trocar_valor(self):
        t = kitserver._trocar_valor
        self.assertEqual(t('LegNumbersFile=\r\n', 'whi_back'), 'LegNumbersFile=whi_back\r\n')
        self.assertEqual(t('NameFontFile=', 'whi_name'), 'NameFontFile=whi_name')
        self.assertEqual(t('Collar=7      ; 1 to 130\n', '9'), 'Collar=9      ; 1 to 130\n')
        self.assertEqual(t('KitFile_srm=u1_srm\r\n', ''), 'KitFile_srm=\r\n')

    def test_registrar_respeita_secoes_e_nomes_proprios(self):
        with tempfile.TemporaryDirectory() as d:
            time_dir = os.path.join(d, 'Time')
            os.makedirs(time_dir)
            with open(os.path.join(time_dir, 'order.ini'), 'w', encoding='utf-8-sig', newline='') as f:
                f.write('p2\n[copa]\np9\n')
            kitserver.registrar_kit(kitserver.Kit('p1', os.path.join(time_dir, 'p1'), 'x', True, novo=True, gk=False))
            kitserver.registrar_kit(kitserver.Kit('p3', os.path.join(time_dir, 'p3'), 'x', True, novo=True, gk=False))
            with open(os.path.join(time_dir, 'order.ini'), encoding='utf-8', newline='') as f:
                self.assertEqual(f.read(), 'p1\np2\np3\n[copa]\np9\n')

            # time com pastas de nome próprio (ex.: Corinthiansp12008): não oferece p1/p2 novos
            outro = os.path.join(d, 'Outro')
            for pasta in ('Timep12008', 'Timeg12008'):
                os.makedirs(os.path.join(outro, pasta))
                with open(os.path.join(outro, pasta, 'config.txt'), 'w') as f:
                    f.write(f'KitFile={pasta}\n')
            with open(os.path.join(outro, 'order.ini'), 'w') as f:
                f.write('Timep12008\n')
            with open(os.path.join(outro, 'gk_order.ini'), 'w') as f:
                f.write('Timeg12008\n')
            kits = kitserver.carregar_kits(kitserver.Time(1, 'Liga\\Outro', outro))
            self.assertEqual([(k.pasta, k.goleiro, k.novo) for k in kits],
                             [('Timep12008', False, False), ('Timeg12008', True, False)])


class TestVersao(unittest.TestCase):
    def test_comparacao(self):
        v = atualizacao._versao
        self.assertLess(v('1.0.0'), v('v1.0.1'))
        self.assertLess(v('1.9.0'), v('1.10.0'))
        self.assertEqual(v('v2'), (2, 0, 0))

    def test_ambiente_limpo_para_o_exe_novo(self):
        temp = r'C:\Users\x\AppData\Local\Temp\_MEI1234'
        amb = atualizacao.ambiente_limpo({
            '_PYI_APPLICATION_HOME_DIR': temp, '_PYI_PARENT_PROCESS_LEVEL': '1', '_MEIPASS2': temp,
            'TCL_LIBRARY': temp + r'\_tcl_data', 'PATH': temp + r';C:\Windows\system32', 'USERNAME': 'x'}, temp)
        self.assertEqual(amb, {'PATH': r'C:\Windows\system32', 'USERNAME': 'x', 'PYINSTALLER_RESET_ENVIRONMENT': '1'})


if __name__ == '__main__':
    unittest.main()
