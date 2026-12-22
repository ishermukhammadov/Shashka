# Shashka — Telegram Mini App

Rus shashkasi (Russian draughts) o'yini Telegram bot ichida ochiladigan Mini App sifatida.

## Fayllar

- `main.py` — bot (aiogram) va API serverni bitta jarayonda ishga tushiradi. Bildirishnomalarni bot yuboradi.
- `server.py` — API: ro'yxatdan o'tish, kunlik bonus, navbat/juftlash, yurishlar, taslim, reyting, do'stlar, bloklash, chat, do'kon, profil, sozlamalar.
- `game.py` — shashka qoidalari: majburiy urish, eng ko'p urishni tanlash, dama, yurishni qo'llash.
- `shop.py` — do'kon katalogi (ramkalar, taxta va dona dizaynlari, yopiq profil), bepul avatarlar.
- `db.py` — SQLite saqlash (`shashka.db`, `DB_PATH` orqali o'zgartiriladi).
- `static/index.html` — Mini App interfeysi.
- `uploads/` — chatdagi foto, video va ovozli xabarlar (`UPLOAD_DIR` orqali o'zgartiriladi).

## Ishga tushirish

```bash
pip install -r requirements.txt
export BOT_TOKEN="<BotFather token>"
export WEBAPP_URL="https://your-domain.example"   # HTTPS manzil, Mini App shu yerdan ochiladi
export PORT=8080
python main.py
```

`WEBAPP_URL` Telegram tomonidan HTTPS orqali ochiladi. Lokal sinash uchun ngrok yoki shunga o'xshash tunnel kerak.
BotFather'da bot uchun Mini App URL'ini ham shu manzilga o'rnating.

## Qoidalar va funksiyalar

**Ro'yxatdan o'tish.** Ism, familiya, nik, viloyat, tuman, tug'ilgan sana, til. 18+ tekshiruvi tug'ilgan sana bo'yicha. Ro'yxatdan o'tganda 30 olmos.

**Olmos.** Kunlik bonus: har kuni Toshkent vaqti bo'yicha 10 olmos, to'planmaydi. Olmos faqat o'yin va kunlik bonus orqali olinadi. Sotib olish yoki to'lov tizimi yo'q.

**Referal.** `t.me/<bot>?start=ref_<telegram_id>` havolasi. Taklif qilingan do'st ro'yxatdan o'tganda taklif qiluvchi 15 olmos oladi. Har bir Telegram hisobi uchun bir marta.

**O'yin.**
- Rus shashkasi qoidalari: majburiy urish, eng ko'p urishni tanlash, dama uzoq masofaga yuradi.
- Yurish: avval donani, keyin nishon katakni bosish. "Taslim bo'lish" tugmasi bor.
- Har bir yurishga 60 soniya. Vaqt tugasa, o'yinchi yutqazadi.
- Ulanish uzilsa: 15 soniya javob bo'lmasa, 60 soniya qayta ulanish muddati beriladi, keyin raqib yutadi.
- 15 ta ketma-ket yurishda hech kim urmasa, durang.
- Stavka: 1, 5, 10 har doim ochiq; 20 — balans 200 dan oshsa; 50 — balans 500 dan oshsa. Balans tushsa, qulf qayta yopiladi.
- Juftlash: tanlangan stavka navbatida tasodifiy raqib. 60 soniya ichida topilmasa, bildirishnoma va boshqa stavka tanlash.
- Ikkala o'yinchi stavka to'laydi. G'olib ikkala stavkani oladi, durang bo'lsa qaytariladi.
- ELO: standart formula, K = 32.

**Reyting.** Olmos bo'yicha. Top 100 va o'zingizning o'rningiz.

**Do'stlar.**
- Telegram ID bo'yicha so'rov. Kiruvchi so'rovni qabul qilish yoki rad etish. Bildirishnomalar bot orqali yuboriladi.
- Do'stlar ro'yxati: oxirgi faollik ("hozir onlayn", "5 daqiqa oldin", "1 hafta oldin"), oxirgi xabar, o'qilmagan xabarlar uchun qizil nuqta.
- Blok: blokdan keyin o'zaro so'rov va chat yo'q, bir-biri bilan o'yin ham tushmaydi.

**Chat (faqat do'stlar bilan).** Matn (1000 belgigacha), foto, video, ovozli xabar (bosib turib yozish). O'qildi belgisi: ✓ yetkazildi, ✓✓ o'qildi.

**Profil.** Avatarga bosilganda: ELO, olmos, g'alaba/durang/mag'lubiyat foizi, o'yin tarixi, do'stlar, hudud va yosh.
- Yopiq profil (500 olmos, do'konda): faqat avatar, ELO va olmos ko'rinadi. Do'st so'rovi baribir yuborish mumkin.

**Do'kon.**
- Avatar: 12 ta bepul emoji, istalgan vaqtda o'zgartiriladi.
- Ramkalar, taxta dizaynlari, dona dizaynlari: har birida 10 ta variant. Narxlar: 0, 5, 10, 20, 35, 50, 100, 150, 200, 350 olmos.
- Oxirgi ikki ramka premium: 3000 ELO kerak.

**Sozlamalar.** Kun/tun mavzu, til, ovoz, profil yopiqligi.

## Testlar

Bu loyihada avtomatik testlar yo'q, lekin server API'si bo'yicha tekshiruvlar o'tkazilgan: ro'yxatdan o'tish, do'stlar, chat, media, do'kon, bloklash, ulanish uzilishi, vaqt tugashi, durang va stavkalar. Test skriptlari loyiha ichida emas.

## Ma'lum cheklovlar

- Bot faqat do'stlik so'rovi, qabul va rad bildirishnomalarini yuboradi. Yangi xabar uchun bildirishnoma yo'q.
- Chat va holat yangilanishi har 2 soniyada so'rov orqali (WebSocket yo'q).
- Ovoz: faqat yurish uchun qisqa signal. Dama bo'lish uchun alohida ovoz yo'q.
- Premium ramkalarda maxsus animatsiya yo'q, faqat rangli chegara.
- Bitta jarayon, SQLite. Ko'p serverga o'tkazish uchun ma'lumotlar bazasi va fayl saqlash o'zgartirilishi kerak.
- Media fayllar shifrlanmaydi; faqat yuboruvchi va qabul qiluvchi ko'ra oladi.

## Taxmin qilingan qoidalar (tasdiqlash kerak)

- Stavka modeli: ikkala o'yinchi ham to'laydi, g'olib ikkala stavkani oladi.
- "15 ta ketma-ket yurish" — ikkala tomonning yurishlari (plylar) sanaladi.
- Viloyatlar: 12 viloyat + Qoraqalpog'iston + Toshkent shahri (14 ta).
- Do'kon narxlari: ramka va dizaynlar 0 dan 350 gacha pog'ona bo'yicha, yopiq profil 500 olmos. Aniq narxlar tasdiqlanishi kerak.
- Ulanish uzilishi: 15 soniya javob bo'lmasa uzilgan hisoblanadi, shundan keyin 60 soniya qayta ulanish.
