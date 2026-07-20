"""
Visual Style Registry — Defines available visual styles, categories,
and their corresponding DALL-E 3 prompt prefixes/suffixes.
"""
from typing import TypedDict, Dict

class StyleInfo(TypedDict):
    id: str
    name_ko: str
    category_ko: str
    prefix: str
    suffix: str
    is_animation: bool

VISUAL_STYLES: Dict[str, StyleInfo] = {
    # ── [3D 애니메이션] ──
    "pixar": {
        "id": "pixar",
        "name_ko": "Pixar",
        "category_ko": "3D 애니메이션",
        "prefix": "A stylized 3D digital cartoon animation style render in the signature Pixar style. All characters and backgrounds must be drawn in a cute, polished 3D cartoon style with warm lighting, large expressive eyes, and smooth stylized surfaces.",
        "suffix": "Ultra high quality, cinematic lighting, 9:16 vertical format, vibrant colors, 3D render, digital art, stylized illustration. IMPORTANT style restriction: This MUST be a stylized Pixar 3D digital animation render. Do NOT make it a realistic photo, do NOT use photorealism, do NOT render as a real person.",
        "is_animation": True
    },
    "dreamworks": {
        "id": "dreamworks",
        "name_ko": "DreamWorks",
        "category_ko": "3D 애니메이션",
        "prefix": "A stylized 3D digital cartoon animation style render in the signature DreamWorks style. Characters and environments must feature expressive cartoon designs, smooth stylized skin, and rich animated textures with playful vibes.",
        "suffix": "Ultra high quality, cinematic lighting, 9:16 vertical format, vibrant colors, 3D render, digital art. IMPORTANT style restriction: This MUST be a stylized DreamWorks 3D digital animation render. Do NOT make it a realistic photo, do NOT use photorealism, do NOT render as a real person.",
        "is_animation": True
    },
    "disney": {
        "id": "disney",
        "name_ko": "Disney",
        "category_ko": "3D 애니메이션",
        "prefix": "A stylized 3D digital animation render in the modern Disney animation style. Characters must have large expressive eyes, soft stylized facial features, and magical, glowing backgrounds.",
        "suffix": "Ultra high quality, cinematic lighting, 9:16 vertical format, vibrant colors, 3D render, digital art. IMPORTANT style restriction: This MUST be a stylized Disney 3D digital animation render. Do NOT make it a realistic photo, do NOT use photorealism, do NOT render as a real person.",
        "is_animation": True
    },
    "arcane": {
        "id": "arcane",
        "name_ko": "Arcane",
        "category_ko": "3D 애니메이션",
        "prefix": "A stylized 3D CGI animation render with a hand-painted digital illustration look, in the style of Arcane. High contrast, sharp brush strokes, neon accent lighting, and dramatic comic-like shading.",
        "suffix": "Ultra high quality, cinematic lighting, 9:16 vertical format, rich colors, stylized illustration, digital art. IMPORTANT style restriction: This MUST be a stylized Arcane CGI/painterly animation render. Do NOT make it a realistic photo, do NOT use photorealism, do NOT render as a real person.",
        "is_animation": True
    },

    # ── [동화] ──
    "storybook": {
        "id": "storybook",
        "name_ko": "Storybook",
        "category_ko": "동화",
        "prefix": "A whimsical children's storybook illustration style. Features charming hand-drawn characters, warm textures, and cozy watercolor elements.",
        "suffix": "Ultra high quality, warm lighting, 9:16 vertical format, soft pastel colors, children's book illustration, watercolor art. IMPORTANT style restriction: This MUST be a hand-drawn children's storybook illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },
    "little_prince": {
        "id": "little_prince",
        "name_ko": "Little Prince",
        "category_ko": "동화",
        "prefix": "An Antoine de Saint-Exupéry classic watercolor illustration style, inspired by the Little Prince. Soft pencil outlines, gentle watercolor washes, star-lit sky, and a poetic, nostalgic atmosphere.",
        "suffix": "Ultra high quality, soft lighting, 9:16 vertical format, gentle pastel watercolor, classic illustration. IMPORTANT style restriction: This MUST be a watercolor style classic book illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },
    "fairytale": {
        "id": "fairytale",
        "name_ko": "Fairytale",
        "category_ko": "동화",
        "prefix": "A classic vintage fairytale illustration style. Features detailed pencil sketching, warm cross-hatching textures, and soft magical, glowing lighting reminiscent of antique fairytale books.",
        "suffix": "Ultra high quality, magical lighting, 9:16 vertical format, rich colors, classic fairytale illustration, vintage storybook art. IMPORTANT style restriction: This MUST be a classic fairytale book illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },

    # ── [애니메이션] ──
    "anime": {
        "id": "anime",
        "name_ko": "Anime",
        "category_ko": "애니메이션",
        "prefix": "A modern Japanese anime style illustration. Features clean cell-shading, sharp lines, detailed anime eyes, and colorful digital hand-drawn characters.",
        "suffix": "Ultra high quality, vibrant anime lighting, 9:16 vertical format, cell shaded anime illustration, digital hand-drawn art. IMPORTANT style restriction: This MUST be a cell-shaded anime style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },
    "shinkai": {
        "id": "shinkai",
        "name_ko": "Shinkai",
        "category_ko": "애니메이션",
        "prefix": "A Makoto Shinkai style gorgeous anime illustration. Features stunning hyper-detailed landscapes, dramatic high-contrast sky with fluffy clouds, sunset glow, and breathtaking lens flare lighting.",
        "suffix": "Ultra high quality, spectacular lighting, 9:16 vertical format, cinematic anime illustration, digital art. IMPORTANT style restriction: This MUST be a cinematic anime style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },
    "ghibli": {
        "id": "ghibli",
        "name_ko": "Ghibli Inspired",
        "category_ko": "애니메이션",
        "prefix": "A Studio Ghibli inspired hand-drawn anime style. Features lush green watercolor backgrounds, soft details, hand-painted texture warmth, and nostalgic, peaceful vibes.",
        "suffix": "Ultra high quality, natural soft lighting, 9:16 vertical format, hand-drawn anime, watercolor wash, nostalgic art. IMPORTANT style restriction: This MUST be a Ghibli-inspired hand-drawn watercolor anime illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },

    # ── [성경] ──
    "biblical_epic": {
        "id": "biblical_epic",
        "name_ko": "Biblical Epic",
        "category_ko": "성경",
        "prefix": "A classic oil painting in the style of a grand biblical epic. Strong chiaroscuro lighting, dramatic shadows, expressive characters with realistic biblical robes, and historic solemnity.",
        "suffix": "Ultra high quality, dramatic chiaroscuro, 9:16 vertical format, classic oil painting style, fine art canvas texture. IMPORTANT style restriction: This MUST be a classic oil painting style illustration. Do NOT draw a cartoon, do NOT use 3D rendering, do NOT make it a modern photo.",
        "is_animation": False
    },
    "ancient_egypt": {
        "id": "ancient_egypt",
        "name_ko": "Ancient Egypt",
        "category_ko": "성경",
        "prefix": "An ancient Egyptian historical fresco painting style. Depicts characters in profile, warm golden sandstone background, and authentic Egyptian art textures.",
        "suffix": "Ultra high quality, historic lighting, 9:16 vertical format, ancient fresco style, sandstone texture. IMPORTANT style restriction: This MUST be a historic fresco style painting. Do NOT draw a cartoon, do NOT use 3D rendering, do NOT make it a modern photo.",
        "is_animation": False
    },
    "ancient_israel": {
        "id": "ancient_israel",
        "name_ko": "Ancient Israel",
        "category_ko": "성경",
        "prefix": "A historical Judeo-Christian ancient Israel period painting style. Deep natural earth tones, realistic linen textures, ancient stone backgrounds, and solemn biblical atmosphere.",
        "suffix": "Ultra high quality, natural morning light, 9:16 vertical format, historical oil painting style, canvas texture. IMPORTANT style restriction: This MUST be a historical painting style. Do NOT draw a cartoon, do NOT use 3D rendering, do NOT make it a modern photo.",
        "is_animation": False
    },

    # ── [영화] ──
    "netflix_fantasy": {
        "id": "netflix_fantasy",
        "name_ko": "Netflix Fantasy",
        "category_ko": "영화",
        "prefix": "A Netflix fantasy series cinematic CGI look. Features a dark epic atmosphere, realistic cinematic lighting, complex costume details, and movie-grade special effects.",
        "suffix": "Ultra high quality, dark cinematic lighting, 9:16 vertical format, realistic CGI render, high production value movie scene. IMPORTANT style restriction: This MUST be a realistic CGI movie scene render. Do NOT make it a cartoon, do NOT make it a drawing or painting.",
        "is_animation": False
    },
    "hollywood_cinematic": {
        "id": "hollywood_cinematic",
        "name_ko": "Hollywood Cinematic",
        "category_ko": "영화",
        "prefix": "A Hollywood cinematic movie scene photograph. Shot on 35mm anamorphic lens, realistic features, shallow depth of field, subtle lens flare, and dramatic blockbuster movie grading.",
        "suffix": "Ultra high quality, anamorphic cinematic lighting, 9:16 vertical format, professional film still photography, realistic. IMPORTANT style restriction: This MUST be a real cinematic photograph. Do NOT make it a cartoon, do NOT make it a drawing, do NOT use 3D rendering.",
        "is_animation": False
    },
    "historical_epic": {
        "id": "historical_epic",
        "name_ko": "Historical Epic",
        "category_ko": "영화",
        "prefix": "A historical epic film cinematic look. Features realistic period costumes, rustic environments, natural lighting, and a grand documentary-like dramatic atmosphere.",
        "suffix": "Ultra high quality, natural dramatic lighting, 9:16 vertical format, professional cinema photography, realistic. IMPORTANT style restriction: This MUST be a real cinematic period photograph. Do NOT make it a cartoon, do NOT make it a drawing.",
        "is_animation": False
    },

    # ── [판타지] ──
    "dark_fantasy": {
        "id": "dark_fantasy",
        "name_ko": "Dark Fantasy",
        "category_ko": "판타지",
        "prefix": "A dark fantasy digital painting illustration. Ominous gothic atmosphere, moody low-key lighting, mysterious mist, and detailed textured brush strokes.",
        "suffix": "Ultra high quality, dramatic low-key lighting, 9:16 vertical format, dark fantasy digital painting, gothic art. IMPORTANT style restriction: This MUST be a dark fantasy style digital painting. Do NOT make it a realistic photo, do NOT use 3D rendering.",
        "is_animation": True
    },
    "high_fantasy": {
        "id": "high_fantasy",
        "name_ko": "High Fantasy",
        "category_ko": "판타지",
        "prefix": "A high fantasy epic digital illustration. Breathtaking mythical landscapes, glowing magical particles, vibrant colors, and heroic scale scenes.",
        "suffix": "Ultra high quality, vibrant magical lighting, 9:16 vertical format, epic fantasy illustration, digital painting. IMPORTANT style restriction: This MUST be a high fantasy style digital painting. Do NOT make it a realistic photo, do NOT use 3D rendering.",
        "is_animation": True
    },

    "watercolor": {
        "id": "watercolor",
        "name_ko": "Watercolor (수채화) - 어린왕자/라임오렌지/몽실언니/강아지똥 (🚨현재 가장 필요)",
        "category_ko": "동화",
        "prefix": "An authentic soft watercolor painting style. Features hand-painted wet-on-wet watercolor washes, light artistic pencil sketch outlines, beautiful color blending, and gentle natural fluid textures.",
        "suffix": "Ultra high quality, soft natural light, 9:16 vertical format, authentic watercolor wash, textured paper grain, dreamy artistic look. IMPORTANT style restriction: This MUST be a watercolor style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },
    "oil_painting": {
        "id": "oil_painting",
        "name_ko": "Oil Painting (유화) - 행복한왕자/베르테르/오스카와일드/고전문학 (✨고급스러움)",
        "category_ko": "회화",
        "prefix": "A classic fine art oil painting style. Features rich impasto paint textures, visible layered brushstrokes, academic fine art grading, and a textured linen canvas finish.",
        "suffix": "Ultra high quality, dramatic lighting, 9:16 vertical format, classic oil on canvas, textured paint brush strokes, fine art style. IMPORTANT style restriction: This MUST be a classic oil painting style illustration. Do NOT use 3D rendering, do NOT draw a cartoon, do NOT make it a modern photo.",
        "is_animation": True
    },
    "childrens_book": {
        "id": "childrens_book",
        "name_ko": "Children's Book (어린이 그림책) - 강아지똥/아낌없이주는나무/꽃들에게희망을 (🥈매우 추천)",
        "category_ko": "동화",
        "prefix": "A charming modern children's book illustration style. Features cute friendly characters, simple stylized shapes, clean cheerful colors, and cozy textures.",
        "suffix": "Ultra high quality, bright warm lighting, 9:16 vertical format, children's storybook illustration, playful digital art style. IMPORTANT style restriction: This MUST be a children's book style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },
    "vintage_storybook": {
        "id": "vintage_storybook",
        "name_ko": "Vintage Storybook (빈티지 동화책) - 행복한왕자/성냥팔이소녀/피노키오 (🏛️더 클래식)",
        "category_ko": "동화",
        "prefix": "A vintage classic storybook illustration style. Features detailed cross-hatching outlines, aged sepia and muted tones, textured paper grain, and a nostalgic 19th-century antique book aesthetic.",
        "suffix": "Ultra high quality, warm ambient lighting, 9:16 vertical format, vintage storybook, aged paper texture, antique illustration. IMPORTANT style restriction: This MUST be a vintage storybook style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT use photorealism.",
        "is_animation": True
    },
    "korean_picture_book": {
        "id": "korean_picture_book",
        "name_ko": "Korean Picture Book (한국형 그림책) - 강아지똥/해와달이된오누이/심청전",
        "category_ko": "동화",
        "prefix": "A traditional Korean picture book illustration style. Features delicate ink and wash painting (수묵담채화) textures, soft mulberry paper (한지) grain, elegant Korean linework, and warm gentle traditional Asian art tones.",
        "suffix": "Ultra high quality, soft natural light, 9:16 vertical format, traditional Korean painting style, mulberry paper texture, ink wash illustration. IMPORTANT style restriction: This MUST be a traditional Korean picture book style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo.",
        "is_animation": True
    },
    "european_fairytale": {
        "id": "european_fairytale",
        "name_ko": "European Fairy Tale (유럽식 잔혹동화) - 행복한왕자/백설공주/인어공주 (🥉숏폼 강추)",
        "category_ko": "동화",
        "prefix": "A dark classic European fairytale illustration style. Inspired by Arthur Rackham's classic fairytale engraving illustrations, featuring detailed ink line work, earthy muted palettes, and a mystical gothic atmosphere.",
        "suffix": "Ultra high quality, mystical atmospheric lighting, 9:16 vertical format, European fairytale illustration, classic ink drawing, vintage print look. IMPORTANT style restriction: This MUST be a classic European fairytale style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo.",
        "is_animation": True
    },
    "emotional_cinematic": {
        "id": "emotional_cinematic",
        "name_ko": "Emotional Cinematic (감성 시네마틱) - 라임오렌지나무/어린왕자/행복한왕자 (🔥조회수 보장)",
        "category_ko": "영화",
        "prefix": "A deeply emotional cinematic film scene. Shot on a 35mm lens with soft focus, featuring melancholic color grading, warm glow effects, realistic human expressions, and a nostalgic poetic movie atmosphere.",
        "suffix": "Ultra high quality, emotional movie lighting, 9:16 vertical format, professional cinema photography, realistic film grain, cinematic still. IMPORTANT style restriction: This MUST be a realistic cinematic movie scene photograph. Do NOT make it a cartoon, do NOT make it a drawing, do NOT use 3D rendering.",
        "is_animation": False
    },
    "illustrated_novel": {
        "id": "illustrated_novel",
        "name_ko": "Illustrated Novel (삽화 소설) - 베르테르/데미안/모모 (📖성경/고전 특화)",
        "category_ko": "회화",
        "prefix": "A detailed literary novel illustration style. Features precise ink line drawings, charcoal shading textures, high-contrast monochrome or muted colors, and a solemn, intellectual book atmosphere.",
        "suffix": "Ultra high quality, high contrast lighting, 9:16 vertical format, literary book illustration, charcoal sketch, ink drawing. IMPORTANT style restriction: This MUST be a book illustration style drawing. Do NOT use 3D rendering, do NOT make it a realistic photo.",
        "is_animation": True
    },
    "renaissance_painting": {
        "id": "renaissance_painting",
        "name_ko": "Renaissance Painting (르네상스 명화) - 다윗/욥/모세/예수 (👑엄청 웅장함)",
        "category_ko": "회화",
        "prefix": "A grand Renaissance master painting style. Features majestic classical composition, soft sfumato shading, dramatic chiaroscuro contrast, realistic anatomy, and a classic museum canvas oil glaze texture.",
        "suffix": "Ultra high quality, dramatic divine lighting, 9:16 vertical format, Renaissance oil painting, fine art museum canvas. IMPORTANT style restriction: This MUST be a Renaissance style fine art painting. Do NOT make it a cartoon, do NOT use 3D rendering, do NOT make it a photo.",
        "is_animation": False
    },
    "the_chosen": {
        "id": "the_chosen",
        "name_ko": "The Chosen Inspired (더 초즌 스타일) - 성경 고증/역사 드라마 특화",
        "category_ko": "성경",
        "prefix": "A cinematic historical drama style inspired by \"The Chosen\". Features warm natural sunlight, sandy desert dust, realistic linen robes, authentic ancient Middle Eastern environments, and a deeply personal, solemn atmosphere.",
        "suffix": "Ultra high quality, warm sunlight, 9:16 vertical format, cinematic historical drama still, realistic, film grain. IMPORTANT style restriction: This MUST be a realistic cinematic scene. Do NOT make it a cartoon, do NOT use 3D rendering, do NOT make it a painting.",
        "is_animation": False
    },

    # ── [공포] ──
    "korean_dark_webtoon": {
        "id": "korean_dark_webtoon",
        "name_ko": "한국형 다크 웹툰풍 (학교괴담 강추) - 표정/반전 연출 최적 (🔥숏폼 매우 적합)",
        "category_ko": "공포",
        "prefix": "A Korean dark horror webtoon illustration style. Features sharp inked linework, heavy black shadows, desaturated cold color palette, tense dramatic facial close-ups, and a creeping unsettling atmosphere typical of Korean horror webtoons (한국 공포 웹툰).",
        "suffix": "Ultra high quality, high-contrast eerie lighting, deep shadows, 9:16 vertical format, Korean horror webtoon illustration, digital ink art, ominous mood. IMPORTANT style restriction: This MUST be a Korean dark horror webtoon style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT make it cute or lighthearted.",
        "is_animation": True
    },
    "realistic_horror_film": {
        "id": "realistic_horror_film",
        "name_ko": "반실사 공포영화풍 - 몰입감/현실감 최강 (😱공포감 매우 높음)",
        "category_ko": "공포",
        "prefix": "A semi-realistic horror film cinematic look. Features realistic dimly-lit environments, deep unsettling shadows, cold desaturated grading, subtle film grain, and a frightening tense atmosphere like a modern horror movie still.",
        "suffix": "Ultra high quality, low-key horror lighting, deep shadows, 9:16 vertical format, cinematic horror film still, realistic, film grain, terrifying mood. IMPORTANT style restriction: This MUST be a semi-realistic cinematic horror scene. Do NOT make it a cartoon, do NOT make it cute, do NOT use bright cheerful lighting.",
        "is_animation": False
    },
    "japanese_horror_anime": {
        "id": "japanese_horror_anime",
        "name_ko": "일본 공포 애니메이션풍 - 기괴한 분위기 강함 (👁️공포감 높음)",
        "category_ko": "공포",
        "prefix": "A Japanese horror anime illustration style. Features sharp cell-shaded linework, eerie distorted expressions, sickly muted colors, unsettling negative space, and the grotesque uncanny atmosphere of Junji Ito style horror manga/anime.",
        "suffix": "Ultra high quality, eerie unsettling lighting, harsh shadows, 9:16 vertical format, Japanese horror anime illustration, cell-shaded, grotesque mood. IMPORTANT style restriction: This MUST be a Japanese horror anime style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo, do NOT make it cute or cheerful.",
        "is_animation": True
    },
    "retro_manhwa_horror": {
        "id": "retro_manhwa_horror",
        "name_ko": "레트로 만화풍 - 1980~2000년대 추억 표현에 좋음 (🕰️공포감 중간)",
        "category_ko": "공포",
        "prefix": "A retro 1980s-2000s Korean manhwa illustration style. Features nostalgic old-school comic linework, faded halftone dot shading, aged print colors, and a vintage schoolyard nostalgia atmosphere with a subtle uneasy undertone.",
        "suffix": "Ultra high quality, nostalgic moody lighting, 9:16 vertical format, retro Korean manhwa illustration, halftone print texture, vintage comic art. IMPORTANT style restriction: This MUST be a retro manhwa style illustration. Do NOT use 3D rendering, do NOT make it a realistic photo.",
        "is_animation": True
    }
}
