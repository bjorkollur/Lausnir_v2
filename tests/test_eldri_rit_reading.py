"""Reading the older law books: lines out of Tesseract and which model reads a book best."""
from engine.processors.eldri_rit import best_model, confidence, layer_lines, ocr_lines

HEAD = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"


def _row(block, par, line, word, left, top, width, height, conf, text):
    return "\t".join(map(str, (5, 1, block, par, line, word, left, top, width, height, conf, text)))


def test_words_are_joined_into_lines_with_place_and_confidence():
    tsv = "\n".join([HEAD, _row(1, 1, 1, 1, 300, 600, 100, 30, 90, "Réttur"), _row(1, 1, 1, 2, 420, 602, 60, 30, 96, "er"),
                     _row(1, 2, 1, 1, 300, 700, 100, 30, 50, "næsta")])
    assert ocr_lines(tsv, scale=300 / 72) == [
        {"par": [1, 1], "conf": 92, "box": [72.0, 144.0, 115.2, 151.7], "text": "Réttur er"},
        {"par": [1, 2], "conf": 50, "box": [72.0, 168.0, 96.0, 175.2], "text": "næsta"}]


def test_rows_that_are_not_words_are_left_out():
    tsv = "\n".join([HEAD, "1\t1\t0\t0\t0\t0\t0\t0\t10\t10\t-1\t", _row(1, 1, 1, 1, 0, 0, 10, 10, 95, " ")])
    assert ocr_lines(tsv, scale=1) == []


def test_layer_words_become_lines_of_the_same_shape():
    words = [(72, 100, 90, 110, "Lög", 0, 0, 0), (95, 101, 99, 110, "nr.", 0, 0, 1), (72, 120, 99, 130, "ný", 1, 0, 0)]
    assert layer_lines(words) == [{"par": [0, 0], "conf": None, "box": [72, 100, 99, 110], "text": "Lög nr."},
                                  {"par": [1, 0], "conf": None, "box": [72, 120, 99, 130], "text": "ný"}]


def test_confidence_weighs_the_lines_by_length():
    assert confidence([{"conf": 90, "text": "aaaaaaaaa"}, {"conf": 0, "text": "b"}]) == 81
    assert confidence([]) == 0


def test_icelandic_stands_unless_another_model_is_clearly_better():
    assert best_model({"isl": [90, 91], "isl+dan": [90.9, 91.5], "frk": [70, 70]}) == "isl"
    assert best_model({"isl": [47, 50], "isl+frk": [88, 90], "frk": [89, 88]}) == "isl+frk"


def test_a_blank_sample_page_does_not_decide():
    assert best_model({"isl": [0, 85, 86], "deu": [0, 94, 95]}) == "deu"
    assert best_model({"isl": [], "deu": []}) == "isl"


def test_the_language_of_a_text():
    from engine.processors.eldri_rit import language
    assert language("Það er ekki að efa að við höfum rétt til þess sem lögin mæla og því er það") == "is"
    assert language("Det er ikke af Betydning, at Loven er som den er, og det gælder ogsaa paa Island") == "da"
    assert language("Das ist nicht mit dem Gesetz und der Verfassung vereinbar, die auch von den Ständen") == "de"
    assert language("Est autem mare quod cum terra non est, ut in iure gentium et ad imperium") == "la"
    assert language("La question est dans les mains du roi, et le peuple des îles que la loi") == "fr"
    assert language("Det är icke av vikt att lagen och fördraget är som de är för Island och Danmark") == "sv"


def test_an_unreadable_text_counts_as_icelandic():
    from engine.processors.eldri_rit import language
    assert language("©rflauncit bcr Síebötferung tt* fdjien im ftriitjjatjr") == "is"
    assert language("") == "is"


def test_a_few_foreign_quotations_do_not_change_the_language():
    from engine.processors.eldri_rit import language
    assert language("Það er regla að lögin gildi og ekki er vikið frá því við dóm. " * 5 + "Das Recht und die Pflicht der Länder") == "is"


def test_the_models_worth_trying_follow_the_language_of_the_text_layer():
    from engine.processors.eldri_rit import models_to_try
    assert models_to_try("is", isl=92) == ["isl+dan"]
    assert models_to_try("de", isl=88) == ["isl+dan", "deu"]
    assert models_to_try("en", isl=93) == ["isl+dan", "eng+lat"]     # a Latin work with its English translation
    assert models_to_try("is", isl=47) == ["isl+dan", "deu", "frk"]


def test_gothic_type_in_icelandic_gets_the_pair_that_reads_it_best():
    from engine.processors.eldri_rit import gothic_model
    assert gothic_model("ad færri verda til ad leggja fyrir sig, er það sem við höfum og ekki að því") == "isl+script/Fraktur"
    assert gothic_model("das Parlament ſich verſammeln ſollte und die Stadt nicht mit der auch") == "frk"


def test_the_cover_page_is_known_by_its_text():
    from engine.processors.eldri_rit import is_cover
    assert is_cover("Jón Ólafsson - Sjálfsstjórn (1901)\nÚtgáfa 1.0 af rafræna skjalinu\nÞetta PDF skjal er hluti afraksturs skönnunar")
    assert not is_cover("Sjálfsstjórn. Reykjavík 1901.")
